"""Create the data stores and queues on AWS, and remove them again.

    export AWS_PROFILE=support-platform
    uv run python scripts/aws.py deploy     # build and deploy everything, then load both shops
    uv run python scripts/aws.py reset      # empty the table and load both shops again
    uv run python scripts/aws.py cost       # what this month has cost so far
    uv run python scripts/aws.py down       # remove everything

Needs Node.js and the AWS CLI. The app itself still runs on your laptop. Its
settings for AWS are written to `.env.aws`.
"""
from __future__ import annotations

import datetime
import json
import os
import pathlib
import subprocess
import sys

import boto3
from dotenv import dotenv_values

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAME, OUT = os.getenv("PLATFORM_NAME", "support-platform"), ROOT / "infra" / "outputs.json"
LAPTOP = ROOT / ".env.aws"


def sh(*cmd: str, **env) -> None:
    print("→", " ".join(cmd))
    subprocess.run(cmd, cwd=ROOT, check=True, env={**os.environ, **env})


def account() -> tuple[str, str]:
    session = boto3.Session()
    who = session.client("sts").get_caller_identity()["Account"]
    region = os.getenv("AWS_REGION") or session.region_name
    print(f"AWS account {who}, region {region}")
    return who, region


def setting(key: str) -> str:
    """From .env, or from the environment."""
    return dotenv_values(ROOT / ".env").get(key) or os.getenv(key) or ""


def outputs() -> dict:
    return json.loads(OUT.read_text())[f"{NAME}-app"]


# ---------------------------------------------------------------- deploy


def cdk(command: str, *more: str) -> None:
    who, region = account()
    sh("npx", "--yes", "aws-cdk@2", command, *more, "--app", "uv run --group infra python infra/app.py",
       "--output", "infra/cdk.out", CDK_DEFAULT_ACCOUNT=who, CDK_DEFAULT_REGION=region,
       PLATFORM_ALARM_EMAIL=setting("EMAIL_TO"), JSII_SILENCE_WARNING_END_OF_LIFE_NODE_VERSION="1")


def deploy() -> None:
    who, region = account()
    sh("npx", "--yes", "aws-cdk@2", "bootstrap", f"aws://{who}/{region}", "--app", "")
    cdk("deploy", "--require-approval", "never", "--outputs-file", str(OUT))
    finish()


def finish() -> None:
    """The parts that need the finished stack: both shops and the laptop's settings."""
    o = outputs()
    if not boto3.resource("dynamodb").Table(NAME).get_item(Key={"pk": "T#urban-nest", "sk": "DOCS"}).get("Item"):
        load_shops()
    LAPTOP.write_text("".join(f"{k}={v}\n" for k, v in {
        "STORE": "aws", "TABLE_NAME": NAME, "STEPS_TABLE_NAME": f"{NAME}-steps", "AWS_REGION": boto3.Session().region_name,
        "STEPS_BUCKET": o["StepsBucket"], "VECTORS_BUCKET": o["VectorsBucket"], "FILES_BUCKET": o["FilesBucket"],
        "SEARCH_MODELS": "fastembed"}.items()))
    print(f"\nReady. Start the app with: uv run --env-file {LAPTOP.name} python -m support_platform.app.api")


def help_centre() -> tuple:
    """The live table and search, used from this laptop."""
    from support_platform.adapters.aws import DynamoTable, S3VectorIndex
    from support_platform.core.config import Settings
    from support_platform.knowledge.search import Search, load_models
    region = boto3.Session().region_name
    table = DynamoTable(NAME, region)
    return table, Search(table, load_models("fastembed", Settings().search_cache_dir), S3VectorIndex(outputs()["VectorsBucket"], region))


def load_shops() -> None:
    from support_platform.shop.seed import load
    print("loaded:", load(*help_centre()))


def reset() -> None:
    account()
    for name, keys in ((NAME, ("pk", "sk")), (f"{NAME}-steps", ("PK", "SK"))):
        table = boto3.resource("dynamodb").Table(name)
        names = {f"#{i}": k for i, k in enumerate(keys)}
        with table.batch_writer() as batch:
            for page in table.meta.client.get_paginator("scan").paginate(
                    TableName=name, ProjectionExpression=",".join(names), ExpressionAttributeNames=names):
                for row in page["Items"]:
                    batch.delete_item(Key=row)
    load_shops()


# ---------------------------------------------------------------- cost and removal
def cost() -> None:
    account()
    today = datetime.date.today()
    got = boto3.client("ce", region_name="us-east-1").get_cost_and_usage(
        TimePeriod={"Start": today.replace(day=1).isoformat(), "End": (today + datetime.timedelta(days=1)).isoformat()},
        Granularity="MONTHLY", Metrics=["UnblendedCost"], GroupBy=[{"Type": "DIMENSION", "Key": "SERVICE"}],
        Filter={"Not": {"Dimensions": {"Key": "RECORD_TYPE", "Values": ["Credit"]}}})
    rows = [(float(g["Metrics"]["UnblendedCost"]["Amount"]), g["Keys"][0]) for g in got["ResultsByTime"][0]["Groups"]]
    for usd, service in sorted(rows, reverse=True):
        print(f"${usd:8.4f}  {service}")
    print(f"${sum(r[0] for r in rows):8.4f}  total this month, before credits (AWS updates this a few times a day)")


def down() -> None:
    who, _ = account()
    if input(f"Delete the whole platform from account {who}? Type its name ({NAME}): ") != NAME:
        return print("Nothing was deleted.")
    o = outputs()
    s3v = boto3.client("s3vectors")
    s3v.delete_index(vectorBucketName=o["VectorsBucket"], indexName="help")
    cdk("destroy", "--force")
    print("Gone.")


if __name__ == "__main__":
    commands = {"deploy": deploy, "finish": finish, "reset": reset, "cost": cost, "down": down}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]]()
