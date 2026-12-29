"""The parts that exist only on AWS, tried against moto (a pretend AWS)."""
from __future__ import annotations

import json
import time

import boto3
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from moto import mock_aws

from support_platform.adapters.aws import DynamoTable, create_resources
from support_platform.ai.models import Scope, scope
from support_platform.app import lambdas
from support_platform.core import tracing
from support_platform.core.config import Settings
from support_platform.core.ports import Put
from support_platform.security.identity import CognitoIdentity, NotAllowed, Principal

REGION = "ap-south-1"


@pytest.fixture
def cognito(monkeypatch):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    ident = CognitoIdentity("x" * 40, REGION, "pool-1", "client-1")
    monkeypatch.setattr(ident.keys, "get_signing_key_from_jwt", lambda t: type("K", (), {"key": key.public_key()}))

    def token(**changes):
        claims = {"iss": ident.issuer, "aud": "client-1", "exp": time.time() + 60, "token_use": "id",
                  "custom:tenant": "urban-nest", "custom:user_id": "chen", "custom:role": "customer"} | changes
        return jwt.encode({k: v for k, v in claims.items() if v is not None}, key, algorithm="RS256")
    return ident, token


def test_a_cognito_login_names_the_shop_and_the_role(cognito):
    ident, token = cognito
    assert ident.login(token()) == Principal("urban-nest", "chen", "customer")


@pytest.mark.parametrize("changes", [
    {"aud": "another-app"}, {"iss": "https://evil.example"}, {"exp": 1}, {"token_use": "access"},
    {"custom:tenant": None}, {"custom:role": "owner of everything"}])
def test_other_tokens_are_refused(cognito, changes):
    ident, token = cognito
    with pytest.raises(NotAllowed):
        ident.login(token(**changes))


def test_our_own_dev_login_does_not_work_with_cognito(cognito):
    ident, _ = cognito
    with pytest.raises(NotAllowed):
        ident.login(jwt.encode({"tenant": "urban-nest", "user_id": "x", "role": "admin"}, "x" * 40, algorithm="HS256"))


def test_agents_work_with_the_keys_of_one_shop(monkeypatch):
    with mock_aws():
        create_resources(Settings(table_name="t", steps_table_name="t-steps", aws_region=REGION))
        asked = []

        class Keys:
            def session(self, tenant):
                asked.append(tenant)
                return boto3.Session(region_name=REGION)
        table = DynamoTable("t", REGION, Keys())
        table.write(Put({"pk": "T#a", "sk": "X"}))
        assert asked == []                                     # our own code, no shop
        mark = scope.set(Scope("a", "chat", "run"))
        try:
            assert table.get("T#a", "X")
        finally:
            scope.reset(mark)
        assert set(asked) == {"a"}


def test_new_rows_go_to_their_queue_and_to_the_audit_bucket(monkeypatch):
    with mock_aws():
        create_resources(Settings(table_name="t", steps_table_name="t-steps", aws_region=REGION))
        boto3.client("s3", region_name=REGION).create_bucket(
            Bucket="audit", CreateBucketConfiguration={"LocationConstraint": REGION})
        from support_platform.adapters.aws import SqsQueue
        store = type("S", (), {"table": DynamoTable("t", REGION), "queue": SqsQueue("t", REGION)})()
        monkeypatch.setattr(lambdas, "storage", lambda: store)
        monkeypatch.setenv("AUDIT_BUCKET", "audit")
        monkeypatch.setenv("AWS_DEFAULT_REGION", REGION)
        event = {"pk": "OUTBOX", "sk": "1", "queue": "payments", "body": {"refund_id": "r1"}}
        store.table.write(Put(event))
        new = lambda item: {"dynamodb": {"NewImage": item}}                       # noqa: E731
        lambdas.stream({"Records": [
            new({"pk": {"S": "OUTBOX"}, "sk": {"S": "1"}, "queue": {"S": "payments"},
                 "body": {"M": {"refund_id": {"S": "r1"}}}}),
            new({"pk": {"S": "T#a#AUDIT"}, "sk": {"S": "E#1"}, "what": {"S": "refund"}})]}, None)
        assert store.queue.receive("payments").body == {"refund_id": "r1"}
        assert store.table.get("OUTBOX", "1") is None
        saved = boto3.client("s3", region_name=REGION).get_object(Bucket="audit", Key="T/a/AUDIT/E/1.json")
        assert json.loads(saved["Body"].read())["what"] == "refund"


def test_one_bad_message_does_not_hold_up_the_others(monkeypatch):
    done, waits = [], []
    monkeypatch.setattr(lambdas.boto3, "client", lambda name: type("Sqs", (), {
        "change_message_visibility": lambda self, **k: waits.append((k["QueueUrl"], k["VisibilityTimeout"]))})())

    def job(body):
        if body["n"] == 2:
            raise RuntimeError("broken")
        done.append(body["n"])
    event = {"Records": [{"messageId": f"m{n}", "body": json.dumps({"n": n}), "receiptHandle": "h",
                          "eventSourceARN": f"arn:aws:sqs:{REGION}:123:q", "attributes": {"ApproximateReceiveCount": "2"}}
                         for n in (1, 2, 3)]}
    assert lambdas._each(event, job) == {"batchItemFailures": [{"itemIdentifier": "m2"}]} and done == [1, 3]
    assert waits == [(f"https://sqs.{REGION}.amazonaws.com/123/q", 20)]      # second try: 20 seconds


def test_traces_are_off_by_default_and_clean_when_on():
    assert tracing.traced({"id": "r"}) == {}
    assert "4111" not in str(tracing._clean([{"text": ("card 4111 1111 1111 1111",)}]))


def test_a_worker_that_stops_lets_its_open_question_finish():
    """Otherwise SQS gives the next message to a worker that is gone, and it stays hidden for minutes."""
    import threading
    import time

    from support_platform.app.worker import Worker
    w = Worker.__new__(Worker)
    w.stop, finished = threading.Event(), []
    w.threads = [threading.Thread(target=lambda: (time.sleep(0.3), finished.append("answered")), daemon=True)]
    w.threads[0].start()
    w.close()
    assert w.stop.is_set() and finished == ["answered"]


