"""Put the platform on AWS, and take it off again.

    export AWS_PROFILE=support-platform
    uv run python scripts/aws.py deploy     # build and deploy everything, then load both shops
    uv run python scripts/aws.py release    # only the code: this is what GitHub runs
    uv run python scripts/aws.py reset      # empty the table and load both shops again
    uv run python scripts/aws.py cost       # what this month has cost so far
    uv run python scripts/aws.py down       # remove everything

Needs Docker (running), Node.js and the AWS CLI. API keys come from `.env`. The
demo password is made up here and saved in `.aws-login.json`, never in git.
"""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import pathlib
import secrets
import subprocess
import sys

import boto3
from dotenv import dotenv_values

ROOT = pathlib.Path(__file__).resolve().parents[1]
NAME, OUT = os.getenv("PLATFORM_NAME", "support-platform"), ROOT / "infra" / "outputs.json"
LOGIN = ROOT / ".aws-login.json"
PEOPLE = {"chen": ("chen_silva_7485", "customer"), "fatima": ("fatima_anderson_7445", "customer"),
          "isabella": ("isabella_brown_3584", "customer"), "amy": ("amy", "approver"),
          "sam": ("sam", "senior_approver"), "ada": ("ada", "admin")}
MODEL, DECISIONS = "openai:gpt-6.2-sol", "openai-decisions:gpt-6-luna"        # the backup is in infra/app.py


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
    """From .env on a laptop, from the environment in GitHub."""
    return dotenv_values(ROOT / ".env").get(key) or os.getenv(key) or ""


def outputs() -> dict:
    return json.loads(OUT.read_text())[f"{NAME}-app"]


# ---------------------------------------------------------------- deploy
def save_secrets() -> None:
    """API keys and our own random secrets, encrypted in Parameter Store."""
    ssm, env = boto3.client("ssm"), dotenv_values(ROOT / ".env")
    have = {p["Name"].rsplit("/", 1)[1] for page in ssm.get_paginator("get_parameters_by_path").paginate(Path=f"/{NAME}/")
            for p in page["Parameters"]}
    for key in ("GROQ_API_KEY", "OPENAI_API_KEY", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL",
                "RESEND_API_KEY", "EMAIL_TO", "LLAMA_CLOUD_API_KEY"):
        if env.get(key):
            ssm.put_parameter(Name=f"/{NAME}/{key}", Value=env[key], Type="SecureString", Overwrite=True)
    for key in {"JWT_SECRET", "COURIER_MCP_KEY"} - have:
        ssm.put_parameter(Name=f"/{NAME}/{key}", Value=secrets.token_urlsafe(48), Type="SecureString")


def cdk(command: str, *more: str, crash_at: str = "") -> None:
    who, region = account()
    sh("npx", "--yes", "aws-cdk@2", command, *more, "--app", "uv run --group infra python infra/app.py",
       "--output", "infra/cdk.out", CDK_DEFAULT_ACCOUNT=who, CDK_DEFAULT_REGION=region,
       PLATFORM_MODEL=MODEL, PLATFORM_DECISION_MODEL=DECISIONS,
       PLATFORM_LOGIN_NAME="shop-support-" + hashlib.sha256((who + NAME.removeprefix("support-platform")).encode()).hexdigest()[:8],
       BUILDX_NO_DEFAULT_ATTESTATIONS="1",
       PLATFORM_CRASH_AT=crash_at, PLATFORM_GITHUB=setting("GITHUB_REPO"),
       PLATFORM_ALARM_EMAIL=setting("EMAIL_TO"), JSII_SILENCE_WARNING_END_OF_LIFE_NODE_VERSION="1")


def deploy() -> None:
    who, region = account()
    save_secrets()
    sh("npx", "--yes", "aws-cdk@2", "bootstrap", f"aws://{who}/{region}", "--app", "")
    cdk("deploy", "--require-approval", "never", "--outputs-file", str(OUT))
    finish()


def release() -> None:
    """New code for a platform that already runs. Secrets, shops and logins stay as they are."""
    cdk("deploy", "--require-approval", "never", "--outputs-file", str(OUT))


def finish() -> None:
    """The parts that need the finished stack: both shops and the demo logins."""
    o = outputs()
    if not boto3.resource("dynamodb").Table(NAME).get_item(Key={"pk": "T#urban-nest", "sk": "DOCS"}).get("Item"):
        load_shops()
    people(o["Pool"])
    print(f"\nReady: {o['Site']}\nDemo logins: {LOGIN.name}")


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


def people(pool: str) -> None:
    """The same six people in each shop, and one platform admin. A real shop would connect its own list."""
    idp = boto3.client("cognito-idp")
    known = LOGIN.exists()
    password = json.loads(LOGIN.read_text())["password"] if known else secrets.token_urlsafe(12) + "-Aa1!"
    names = []
    for tenant, team in (("urban-nest", PEOPLE), ("everyday-store", PEOPLE), ("platform", {"pia": ("pia", "platform_admin")})):
        for first, (user, role) in team.items():
            name = f"{first}.{tenant}"
            names.append(name)
            facts = [{"Name": f"custom:{k}", "Value": v} for k, v in (("tenant", tenant), ("user_id", user), ("role", role))]
            try:
                idp.admin_create_user(UserPoolId=pool, Username=name, MessageAction="SUPPRESS", UserAttributes=facts)
            except idp.exceptions.UsernameExistsException:
                if known:
                    continue                              # leave it alone: the shop's admin may have changed it
            idp.admin_set_user_password(UserPoolId=pool, Username=name, Password=password, Permanent=True)
    LOGIN.write_text(json.dumps({"site": outputs()["Site"], "password": password, "names": names}, indent=2))
    LOGIN.chmod(0o600)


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
    ssm = boto3.client("ssm")
    for page in ssm.get_paginator("get_parameters_by_path").paginate(Path=f"/{NAME}/"):
        for p in page["Parameters"]:
            ssm.delete_parameter(Name=p["Name"])
    print(f"Gone. The audit bucket {o['AuditBucket']} is locked for one day. Delete it tomorrow in the S3 console.")


if __name__ == "__main__":
    commands = {"deploy": deploy, "release": release, "finish": finish, "reset": reset, "cost": cost, "down": down}
    if len(sys.argv) != 2 or sys.argv[1] not in commands:
        sys.exit(__doc__)
    commands[sys.argv[1]]()
