"""The AWS version: one DynamoDB table, one SQS queue per job type.

Set AWS_ENDPOINT_URL to test against a local simulator instead of real AWS.
"""
from __future__ import annotations

import json
import re
import time
from decimal import Decimal

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from ..ai.models import scope
from ..core.config import Settings
from ..core.ports import Check, Conflict, Delete, Message, Put

RACE = {"ConditionalCheckFailedException", "TransactionCanceledException",
        "TransactionConflictException", "TransactionInProgressException"}


def to_dynamo(x):
    """DynamoDB has no floats, only exact decimals."""
    if isinstance(x, float):
        return Decimal(str(x))
    if isinstance(x, dict):
        return {k: to_dynamo(v) for k, v in x.items()}
    if isinstance(x, (list, tuple)):
        return [to_dynamo(v) for v in x]
    return x


def from_dynamo(x):
    if isinstance(x, Decimal):
        return int(x) if x == x.to_integral_value() else float(x)
    if isinstance(x, dict):
        return {k: from_dynamo(v) for k, v in x.items()}
    if isinstance(x, list):
        return [from_dynamo(v) for v in x]
    return x


class ShopKeys:
    """Short-lived AWS keys that open the rows of one shop and no other. While
    the agents work for a shop, every database call uses these. A bug in our
    own tenant checks would then get "access denied", not another shop's data."""

    def __init__(self, role_arn: str, region: str):
        self.role, self.region, self.kept = role_arn, region, {}
        self.sts = boto3.client("sts", region_name=region)

    def session(self, tenant: str) -> boto3.Session:
        session, until = self.kept.get(tenant, (None, 0))
        if until < time.time():
            c = self.sts.assume_role(RoleArn=self.role, RoleSessionName=tenant, DurationSeconds=3600,
                                     Tags=[{"Key": "tenant", "Value": tenant}])["Credentials"]
            session = boto3.Session(c["AccessKeyId"], c["SecretAccessKey"], c["SessionToken"], self.region)
            self.kept[tenant] = session, time.time() + 3000
        return session


class DynamoTable:
    def __init__(self, name: str, region: str, shop_keys: ShopKeys | None = None):
        self.name, self.region, self.shop_keys = name, region, shop_keys
        self.own = boto3.resource("dynamodb", region_name=region).Table(name)
        self.per_shop: dict = {}

    @property
    def table(self):
        who = scope.get()                          # set while the agents work on a run
        if not (self.shop_keys and who):
            return self.own
        session = self.shop_keys.session(who.tenant)
        kept = self.per_shop.get(who.tenant)
        if not kept or kept[0] is not session:
            kept = self.per_shop[who.tenant] = session, session.resource("dynamodb").Table(self.name)
        return kept[1]

    @property
    def client(self):
        return self.table.meta.client              # speaks plain Python types

    def get(self, pk, sk):
        got = self.table.get_item(Key={"pk": pk, "sk": sk}, ConsistentRead=True)
        return from_dynamo(got.get("Item"))

    def _query(self, limit, **kw):
        items, start = [], {}
        while len(items) < limit:
            page = self.table.query(Limit=limit - len(items), **kw, **start)
            items += page["Items"]
            if "LastEvaluatedKey" not in page:
                break
            start = {"ExclusiveStartKey": page["LastEvaluatedKey"]}
        return from_dynamo(items)

    def query(self, pk, prefix="", limit=1000, newest_first=False):
        cond, values = "pk = :p", {":p": pk}
        if prefix:
            cond, values = cond + " AND begins_with(sk, :s)", {**values, ":s": prefix}
        return self._query(limit, KeyConditionExpression=cond, ConsistentRead=True,
                           ExpressionAttributeValues=values,
                           ScanIndexForward=not newest_first)

    def due(self, gpk, upto, limit=100):
        return self._query(limit, IndexName="due",
                           KeyConditionExpression="gpk = :p AND gsk <= :s",
                           ExpressionAttributeValues={":p": gpk, ":s": upto})

    def write(self, *ops):
        calls = []
        for op in ops:
            if isinstance(op, Put):
                have = op.item.get("v", 0)
                put = {"TableName": self.name,
                       "Item": to_dynamo({k: v for k, v in op.item.items() if v is not None}
                                         | {"v": have + 1})}
                if not op.force:
                    if have:
                        put |= {"ConditionExpression": "v = :v",
                                "ExpressionAttributeValues": {":v": have}}
                    else:
                        put["ConditionExpression"] = "attribute_not_exists(pk)"
                calls.append({"Put": put})
            elif isinstance(op, Delete):
                calls.append({"Delete": {"TableName": self.name,
                                         "Key": {"pk": op.pk, "sk": op.sk}}})
            elif isinstance(op, Check):
                names = {f"#n{i}": k for i, k in enumerate(op.equals)}
                values = {f":n{i}": to_dynamo(v) for i, v in enumerate(op.equals.values())}
                calls.append({"ConditionCheck": {
                    "TableName": self.name, "Key": {"pk": op.pk, "sk": op.sk},
                    "ConditionExpression": " AND ".join(
                        f"#n{i} = :n{i}" for i in range(len(names))),
                    "ExpressionAttributeNames": names,
                    "ExpressionAttributeValues": values}})
        try:
            self.client.transact_write_items(TransactItems=calls)
        except ClientError as e:
            if e.response["Error"]["Code"] in RACE:
                raise Conflict(str(e)) from e
            raise
        for op in ops:
            if isinstance(op, Put):
                op.item["v"] = op.item.get("v", 0) + 1

    def increment(self, pk, sk, field, by, ceiling=None):
        kw: dict = {"Key": {"pk": pk, "sk": sk}, "UpdateExpression": "ADD #f :b",
                    "ExpressionAttributeNames": {"#f": field},
                    "ExpressionAttributeValues": {":b": by}}
        if ceiling is not None and by > 0:
            if by > ceiling:
                return False
            kw["ConditionExpression"] = "attribute_not_exists(#f) OR #f <= :room"
            kw["ExpressionAttributeValues"][":room"] = ceiling - by
        try:
            self.table.update_item(**kw)
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] in RACE:
                return False
            raise


class SqsQueue:
    wait_seconds = 0        # how long AWS may keep a question open until a message comes

    def __init__(self, prefix: str, region: str):
        self.prefix, self.sqs, self.urls = prefix, boto3.client("sqs", region_name=region), {}

    def url(self, queue):
        if queue not in self.urls:
            self.urls[queue] = self.sqs.get_queue_url(
                QueueName=f"{self.prefix}-{queue}")["QueueUrl"]
        return self.urls[queue]

    def send(self, queue, body, delay=0):
        self.sqs.send_message(QueueUrl=self.url(queue), MessageBody=json.dumps(body),
                              DelaySeconds=min(int(delay), 900))

    def receive(self, queue):
        got = self.sqs.receive_message(
            QueueUrl=self.url(queue), MaxNumberOfMessages=1, WaitTimeSeconds=self.wait_seconds,
            AttributeNames=["ApproximateReceiveCount"]).get("Messages")
        if not got:
            return None
        m = got[0]
        return Message(queue, json.loads(m["Body"]), m["ReceiptHandle"],
                       int(m["Attributes"]["ApproximateReceiveCount"]))

    def ack(self, message):
        self.sqs.delete_message(QueueUrl=self.url(message.queue), ReceiptHandle=message.receipt)

    def depth(self, queue):
        a = self.sqs.get_queue_attributes(QueueUrl=self.url(queue), AttributeNames=[
            "ApproximateNumberOfMessages", "ApproximateNumberOfMessagesNotVisible"])["Attributes"]
        return sum(int(v) for v in a.values())

    def dead(self, queue):
        got = self.sqs.receive_message(QueueUrl=self.url(f"{queue}-dead"),
                                       MaxNumberOfMessages=10, VisibilityTimeout=1)
        return [json.loads(m["Body"]) for m in got.get("Messages", [])]


class S3Files:
    """Files in a private bucket. The browser sends and opens them directly at S3,
    with an address that works for a few minutes and for this one file only."""

    def __init__(self, bucket: str, region: str):
        self.bucket = bucket
        self.s3 = boto3.client("s3", region_name=region, endpoint_url=f"https://s3.{region}.amazonaws.com",
                               config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}))

    def put(self, key, data, mime):
        self.s3.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=mime)

    def get(self, key):
        return self.s3.get_object(Bucket=self.bucket, Key=key)["Body"].read()

    def has(self, key):
        return self.s3.list_objects_v2(Bucket=self.bucket, Prefix=key, MaxKeys=1)["KeyCount"] > 0

    def delete(self, prefix):
        found = self.s3.list_objects_v2(Bucket=self.bucket, Prefix=prefix).get("Contents", [])
        if found:
            self.s3.delete_objects(Bucket=self.bucket, Delete={"Objects": [{"Key": f["Key"]} for f in found]})

    def link(self, key, download_as=""):
        name = re.sub(r'[^\w. -]', "_", download_as, flags=re.A)
        return self.s3.generate_presigned_url("get_object", ExpiresIn=300, Params={"Bucket": self.bucket, "Key": key} | (
            {"ResponseContentDisposition": f'attachment; filename="{name}"'} if name else {}))

    def upload_form(self, key, max_bytes):
        return self.s3.generate_presigned_post(self.bucket, key, ExpiresIn=600, Conditions=[["content-length-range", 1, max_bytes]])


class S3VectorIndex:
    """Help articles in S3 Vectors. AWS does the comparing, and a search can
    only return entries of this shop, its live documents and this audience.
    (The field `version` holds the document's id.)"""

    def __init__(self, bucket: str, region: str, index: str = "help"):
        self.where = {"vectorBucketName": bucket, "indexName": index}
        self.s3v = boto3.client("s3vectors", region_name=region)

    @staticmethod
    def _keys(tenant, doc, count):
        return [f"{tenant}/{doc}/{i:04d}" for i in range(count)]

    def read(self, tenant, doc, count):
        names, found = self._keys(tenant, doc, count), {}
        for i in range(0, count, 100):
            got = self.s3v.get_vectors(**self.where, keys=names[i:i + 100], returnMetadata=True)["vectors"]
            found |= {v["key"]: v["metadata"] for v in got}
        return [found[n] for n in names if n in found]

    def remove(self, tenant, doc, count):
        names = self._keys(tenant, doc, count)
        for i in range(0, count, 500):
            self.s3v.delete_vectors(**self.where, keys=names[i:i + 500])

    def save(self, tenant, version, chunks, vectors):
        rows = [{"key": f"{tenant}/{version}/{i:04d}", "data": {"float32": [float(x) for x in vec]},
                 "metadata": {"tenant": tenant, "version": version, **c}}
                for i, (c, vec) in enumerate(zip(chunks, vectors, strict=True))]
        for i in range(0, len(rows), 100):
            self.s3v.put_vectors(**self.where, vectors=rows[i:i + 100])

    def nearest(self, tenant, docs, vector, audience, k):
        got = self.s3v.query_vectors(
            **self.where, topK=k, queryVector={"float32": [float(x) for x in vector]},
            returnMetadata=True, returnDistance=True,
            filter={"$and": [{"tenant": {"$eq": tenant}}, {"version": {"$in": docs}},
                             {"audience": {"$eq": audience}}]})["vectors"]
        return [{**v["metadata"], "closeness": 1 - v["distance"]} for v in got
                if v["metadata"]["tenant"] == tenant]                    # checked again before use


def create_resources(cfg: Settings) -> None:
    """Create the tables and queues in the local simulator. On real AWS the
    CDK stack owns them; this function is never called there."""
    from . import QUEUES
    db = boto3.client("dynamodb", region_name=cfg.aws_region)
    s = lambda n: {"AttributeName": n, "AttributeType": "S"}                 # noqa: E731
    key = lambda h, r: [{"AttributeName": h, "KeyType": "HASH"},             # noqa: E731
                        {"AttributeName": r, "KeyType": "RANGE"}]
    db.create_table(TableName=cfg.table_name, BillingMode="PAY_PER_REQUEST",
                    KeySchema=key("pk", "sk"),
                    AttributeDefinitions=[s("pk"), s("sk"), s("gpk"), s("gsk")],
                    GlobalSecondaryIndexes=[{"IndexName": "due", "KeySchema": key("gpk", "gsk"),
                                             "Projection": {"ProjectionType": "ALL"}}])
    db.create_table(TableName=cfg.steps_table_name, BillingMode="PAY_PER_REQUEST",
                    KeySchema=key("PK", "SK"), AttributeDefinitions=[s("PK"), s("SK")])
    sqs = boto3.client("sqs", region_name=cfg.aws_region)
    for q in QUEUES:
        dead = sqs.create_queue(QueueName=f"{cfg.table_name}-{q}-dead")["QueueUrl"]
        arn = sqs.get_queue_attributes(QueueUrl=dead, AttributeNames=["QueueArn"])["Attributes"]["QueueArn"]
        sqs.create_queue(QueueName=f"{cfg.table_name}-{q}", Attributes={
            "VisibilityTimeout": str(max(int(cfg.visibility_seconds), 1)),
            "RedrivePolicy": json.dumps({"deadLetterTargetArn": arn, "maxReceiveCount": 5})})


def open_aws(cfg: Settings):
    from langgraph_checkpoint_aws import DynamoDBSaver

    from . import Storage, open_files
    shop_keys = ShopKeys(cfg.tenant_role_arn, cfg.aws_region) if cfg.tenant_role_arn else None
    # consistent_read: a second worker must see the newest step, not one from a moment ago.
    saver = DynamoDBSaver(table_name=cfg.steps_table_name, region_name=cfg.aws_region, consistent_read=True,
                          s3_offload_config={"bucket_name": cfg.steps_bucket} if cfg.steps_bucket else None)
    return Storage(DynamoTable(cfg.table_name, cfg.aws_region, shop_keys),
                   SqsQueue(cfg.table_name, cfg.aws_region), saver, open_files(cfg))


class CognitoDirectory:
    """The logins of all shops are in one Cognito pool, each stamped with its shop."""

    def __init__(self, pool: str, region: str):
        self.pool, self.idp = pool, boto3.client("cognito-idp", region_name=region)

    def list(self, tenant):
        out = []
        for page in self.idp.get_paginator("list_users").paginate(UserPoolId=self.pool):
            for u in page["Users"]:
                facts = {a["Name"]: a["Value"] for a in u["Attributes"]}
                if facts.get("custom:tenant") == tenant:
                    out.append({"login": u["Username"], "user_id": facts["custom:user_id"],
                                "role": facts["custom:role"], "active": u["Enabled"]})
        return out

    def add(self, tenant, login, user_id, role, password):
        self.idp.admin_create_user(
            UserPoolId=self.pool, Username=login, MessageAction="SUPPRESS", TemporaryPassword=password,
            UserAttributes=[{"Name": f"custom:{k}", "Value": v}
                            for k, v in (("tenant", tenant), ("user_id", user_id), ("role", role))])
        return True

    def set_role(self, login, role):
        self.idp.admin_update_user_attributes(UserPoolId=self.pool, Username=login,
                                              UserAttributes=[{"Name": "custom:role", "Value": role}])

    def set_active(self, login, active):
        change = self.idp.admin_enable_user if active else self.idp.admin_disable_user
        change(UserPoolId=self.pool, Username=login)
        if not active:
            self.idp.admin_user_global_sign_out(UserPoolId=self.pool, Username=login)
