"""The platform on AWS Lambda. Same code as on the laptop, one function per job.

    api      API Gateway        the HTTP API
    runs     SQS queue "runs"   the agents, one customer message at a time
    payments SQS queue          pays saved refunds
    events   SQS queue          carries out what a person approved, and sends emails
    documents SQS queue         reads uploaded documents
    stream   DynamoDB stream    sends saved events to their queue, copies the
                                audit log to a locked S3 bucket
    minute   every minute       crash recovery, late approvals, forgotten events
    courier  its own address    the pretend courier company's MCP server

Everything slow is built once per machine and kept for the next message.
"""
from __future__ import annotations

import json
import logging
import os
from functools import cache

import boto3

from ..adapters import open_storage
from ..core.config import Settings
from ..core.ports import Delete

logging.getLogger().setLevel(logging.INFO)
for noisy in ("httpx", "mcp", "botocore"):
    logging.getLogger(noisy).setLevel(logging.WARNING)
log = logging.getLogger(__name__)


@cache
def worker():
    from .platform import build
    from .worker import Worker
    return Worker(build())


@cache
def storage():
    return open_storage(Settings.from_env())


# ---------------------------------------------------------------- the API
@cache
def _api():
    from mangum import Mangum

    from .api import create_app, prepare
    app = create_app()
    prepare(app, worker().p)
    return Mangum(app, lifespan="off")


def api(event, context):
    return _api()(event, context)


# ---------------------------------------------------------------- the queues
def _each(event: dict, job) -> dict:
    """Handle every message. One that failed is tried again after 10, 20, 40 and
    80 seconds, then it goes to the dead-letter queue. Without this it would stay
    hidden for the queue's whole waiting time: 6 minutes for a chat."""
    failed = []
    for r in event["Records"]:
        try:
            job(json.loads(r["body"]))
        except Exception:
            tries = int(r["attributes"]["ApproximateReceiveCount"])
            log.exception("message failed (try %s): %s", tries, r["body"])
            region, account, name = r["eventSourceARN"].split(":")[3:]
            boto3.client("sqs").change_message_visibility(
                QueueUrl=f"https://sqs.{region}.amazonaws.com/{account}/{name}", ReceiptHandle=r["receiptHandle"],
                VisibilityTimeout=5 * 2 ** tries if tries < 5 else 0)
            failed.append({"itemIdentifier": r["messageId"]})
    return {"batchItemFailures": failed}


def runs(event, context):
    from ..core.tracing import flush
    try:
        return _each(event, lambda body: worker().do_run(body))
    finally:
        flush()


def payments(event, context):
    return _each(event, lambda body: worker().do_payment(body))


def events(event, context):
    return _each(event, lambda body: worker().do_event(body))


def documents(event, context):
    return _each(event, lambda body: worker().do_document(body))


# ---------------------------------------------------------------- the glue
def stream(event, context):
    """New rows in the table, moments after they were saved."""
    from boto3.dynamodb.types import TypeDeserializer

    from ..adapters.aws import from_dynamo
    read, s = TypeDeserializer().deserialize, storage()
    for r in event["Records"]:
        item = from_dynamo({k: read(v) for k, v in r["dynamodb"]["NewImage"].items()})
        if item["pk"] == "OUTBOX":
            s.queue.send(item["queue"], item["body"])
            s.table.write(Delete(item["pk"], item["sk"]))
        else:                                               # an audit entry
            key = f"{item['pk']}/{item['sk']}.json".replace("#", "/")
            boto3.client("s3").put_object(Bucket=os.environ["AUDIT_BUCKET"], Key=key,
                                          Body=json.dumps(item, sort_keys=True), ContentType="application/json")


def minute(event, context):
    from ..agents.runs import Runs
    from ..core.journal import Audit
    from ..shop.approvals import Approvals
    from ..shop.payments import relay
    s, cfg = storage(), Settings.from_env()
    done = {"recovered": Runs(s.table, cfg.lease_seconds, cfg.max_attempts).recover(),
            "moved_up": Approvals(s.table, Audit(s.table)).move_up_late_ones(),
            "sent": relay(s.table, s.queue)}
    if any(done.values()):
        log.info("minute: %s", done)
    return done


@cache
def _courier_key() -> None:
    """The courier is another company: it may read its own key and nothing else."""
    found = boto3.client("ssm").get_parameter(Name=os.environ["SECRETS_PATH"] + "COURIER_MCP_KEY", WithDecryption=True)
    os.environ["COURIER_KEY"] = found["Parameter"]["Value"]


def courier(event, context):
    import sys

    from mangum import Mangum

    from ..core.config import ROOT
    sys.path.insert(0, str(ROOT / "servers"))
    from courier_server import web_app
    _courier_key()
    return Mangum(web_app(), lifespan="on")(event, context)
