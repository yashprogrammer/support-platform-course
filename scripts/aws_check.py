"""Use the app on this laptop with its data on AWS, and look behind the curtain.

    export AWS_PROFILE=support-platform
    uv run --env-file .env.aws python scripts/aws_check.py

One question and one refund with real AWS storage. MODEL from `.env` answers.
"""
from __future__ import annotations

import time

import boto3
from aws import NAME, outputs

from support_platform.app.platform import build
from support_platform.app.worker import Worker

URBAN, CHEN = "urban-nest", "chen_silva_7485"


def finish(p, run: dict) -> dict:
    end = time.time() + 150
    while time.time() < end:
        now = p.runs.get(URBAN, run["id"])
        if now["status"] not in ("queued", "running"):
            return now
        time.sleep(0.5)
    raise SystemExit(f"no answer in 150 seconds: {now}")


def main() -> None:
    p, stack = build(), outputs()
    assert p.cfg.store == "aws", "start this with --env-file .env.aws"
    table, worker = boto3.resource("dynamodb").Table(NAME), Worker(p)
    worker.start()
    run = finish(p, p.runs.start(URBAN, CHEN, "What is your return policy?"))
    row = table.get_item(Key={"pk": run["pk"], "sk": "RUN"}, ConsistentRead=True)["Item"]
    assert "30 days" in row["reply"], row["reply"]
    print("ok    the answer went through SQS and is saved in DynamoDB\n     ", row["reply"][:100])
    hits = p.search.find(URBAN, "When is shipping free?")
    assert "Vector" in type(p.search.index).__name__ and hits[0].doc.startswith("shipping")
    print("ok    the search reads S3 Vectors:", hits[0].title)
    p.storage.files.put("check/hello.txt", b"hello", "text/plain")
    seen = boto3.client("s3").get_object(Bucket=stack["FilesBucket"], Key="check/hello.txt")["Body"].read()
    p.storage.files.delete("check/")
    assert seen == b"hello"
    print("ok    a file was saved in the private bucket and removed again")
    order = next((o for o in p.storage.table.query(f"T#{URBAN}", "ORDER#") if o["user_id"] == CHEN and o["status"] == "delivered"
                  and sum(i["price"] for i in o["items"]) <= 200), None)          # above that, a person decides
    if not order:
        print("--    no small order is left to return. For fresh ones: uv run python scripts/aws.py reset")
    else:
        run = finish(p, p.runs.start(URBAN, CHEN, f"I want to return order {order['order_id']}. It does not fit."))
        assert run["status"] == "waiting_confirmation", run
        assert boto3.resource("dynamodb").Table(f"{NAME}-steps").scan(Limit=5)["Items"]
        print("ok    the agents wait for a yes, and LangGraph saved their steps in the second table")
        p.runs.answer(run, True)
        finish(p, run)
        for _ in range(60):
            [refund] = [r for r in p.storage.table.query(f"T#{URBAN}", "REFUND#") if r["order_id"] == order["order_id"]]
            if refund["status"] == "paid":
                break
            time.sleep(1)
        assert refund["status"] == "paid", refund
        print(f"ok    a refund of ${refund['cents'] / 100:.2f} went through the payments queue and was paid once")
    who = boto3.client("sts").get_caller_identity()["Account"]
    limit = boto3.client("budgets", region_name="us-east-1").describe_budget(AccountId=who, BudgetName=NAME)["Budget"]["BudgetLimit"]
    print(f"ok    the budget alarm watches ${float(limit['Amount']):.0f} a month")
    worker.stop.set()


if __name__ == "__main__":
    main()
