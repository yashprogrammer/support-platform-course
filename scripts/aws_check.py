"""Use the platform on AWS the way people do, and check every use case.

    export AWS_PROFILE=support-platform
    uv run --env-file .env.aws python -m support_platform.app.worker      # in another window
    uv run python scripts/aws.py reset && uv run python scripts/aws_check.py [name …]

Every request goes to the public web address with a real Cognito login. Your
AWS keys are used only to get those logins, to look behind the curtain, and to
cause trouble on purpose. This costs a few cents of OpenAI use.
"""
from __future__ import annotations

import json
import random
import re
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import boto3
import httpx
from aws import LOGIN, NAME, outputs

STACK, PASSWORD = outputs(), json.loads(LOGIN.read_text())["password"]
WEB = httpx.Client(base_url=STACK["Site"], timeout=40)
TABLE = boto3.resource("dynamodb").Table(NAME)
URBAN, EVERYDAY = "urban-nest", "everyday-store"
CHECKS, BUSY = [], []
HANDED_OVER = "I want to get this right"        # polite, but not an answer


def check(f):
    CHECKS.append(f)
    return f


class Person:
    """Somebody signed in on the web page."""
    tokens: dict = {}

    def __init__(self, first: str, shop: str = URBAN):
        name = f"{first}.{shop}"
        if name not in self.tokens:
            self.tokens[name] = boto3.client("cognito-idp").admin_initiate_auth(
                UserPoolId=STACK["Pool"], ClientId=STACK["Client"], AuthFlow="ADMIN_USER_PASSWORD_AUTH",
                AuthParameters={"USERNAME": name, "PASSWORD": PASSWORD})["AuthenticationResult"]["IdToken"]
        self.shop, self.head, self.chat = shop, {"authorization": f"Bearer {self.tokens[name]}"}, None

    def get(self, path):
        return self._ask("GET", path)

    def post(self, path, **body):
        return self._ask("POST", path, json=body)

    def _ask(self, method, path, **more):
        """Like the page: when all machines are busy, wait a moment and ask again."""
        for tries in range(1, 9):
            r = WEB.request(method, path, headers=self.head, **more)
            if r.status_code != 503:
                break
            BUSY.append(path)
            time.sleep(tries * 0.4 + random.random() * 0.6)
        return r

    def say(self, text: str) -> dict:
        r = self.post("/v1/chat", message=text, conversation_id=self.chat, send_id=uuid.uuid4().hex)
        assert r.status_code == 202, r.text
        self.chat = r.json()["conversation_id"]
        return self.wait(r.json()["run_id"])

    def wait(self, run: str, seconds: float = 150) -> dict:
        end = time.time() + seconds
        while time.time() < end:
            r = self.get(f"/v1/runs/{run}").json()
            if r["status"] not in ("queued", "running"):
                return r
            time.sleep(1)
        raise AssertionError(f"no answer after {seconds} s")

    def yes(self, run: dict, yes: bool = True) -> dict:
        assert run["status"] == "waiting_confirmation", run
        self.post(f"/v1/runs/{run['id']}/confirm", yes=yes)
        return self.wait(run["id"])

    def orders(self) -> list[dict]:
        """Cheapest first."""
        return sorted(self.get("/v1/orders").json(), key=lambda o: float(o["total"].strip("$").replace(",", "")))

    def news(self) -> str:
        return "\n".join(m["text"] for m in self.get(f"/v1/conversations/{self.chat}").json()["messages"])


def rows(pk: str, prefix: str) -> list[dict]:
    return TABLE.query(KeyConditionExpression="pk = :p AND begins_with(sk, :s)", ConsistentRead=True,
                       ExpressionAttributeValues={":p": pk, ":s": prefix})["Items"]


def refunds(order: str, shop: str = URBAN) -> list[dict]:
    return [r for r in rows(f"T#{shop}", "REFUND#") if r["order_id"] == order]


def paid(order: str, shop: str = URBAN, seconds: float = 40) -> dict:
    """The refund, once the bank has it. Fails if there is not exactly one."""
    end = time.time() + seconds
    while time.time() < end:
        found = refunds(order, shop)
        if found and found[0]["status"] == "paid":
            assert len(found) == 1
            return found[0]
        time.sleep(1)
    raise AssertionError(f"not paid: {found}")


def bank_calls(refund: dict) -> int:
    return len(rows("BANK", refund["id"]))


def profile(user: str, shop: str = URBAN) -> dict:
    return TABLE.get_item(Key={"pk": f"T#{shop}", "sk": f"USER#{user}"}, ConsistentRead=True)["Item"]


def tools(run: dict, shop: str = URBAN) -> list[str]:
    return [e["text"] for e in rows(f"T#{shop}#R#{run['id']}", "EV#") if e["kind"] == "tool_result"]


# ---------------------------------------------------------------- signing in
@check
def nobody_gets_in_without_signing_in():
    assert WEB.get("/v1/orders").status_code == 401
    assert WEB.get("/v1/orders", headers={"authorization": "Bearer made.up.token"}).status_code == 401
    assert "Your chats" in WEB.get("/").text and WEB.get("/dev/login").status_code in (403, 404)
    return "401 without a token and with a made-up token"


@check
def a_customer_sees_only_their_own_orders():
    a, b = Person("chen"), Person("chen", EVERYDAY)
    mine, other = {o["id"] for o in a.orders()}, {o["id"] for o in b.orders()}
    assert mine and other and not mine & other
    assert a.get("/v1/approvals").status_code == 403
    return f"{len(mine)} orders in one shop, {len(other)} different ones in the other"


# ---------------------------------------------------------------- questions
@check
def each_shop_answers_from_its_own_articles():
    q = "What is your return policy?"
    a, b = Person("chen").say(q), Person("chen", EVERYDAY).say(q)
    assert "30 days" in a["reply"] and "30 days" not in b["reply"], (a["reply"], b["reply"])
    again = Person("fatima").say("What's your return policy?")
    assert again["steps"][-1] == "Found a ready answer", again["steps"]
    return "Urban Nest says 30 days, Everyday Store does not, and the second asker got the saved answer"


# ---------------------------------------------------------------- a person takes over
@check
def staff_are_not_customers():
    r = Person("amy").post("/v1/chat", message="Which size do I wear?", send_id=uuid.uuid4().hex)
    assert r.status_code == 403 and "signed in as staff" in r.text
    return r.json()["detail"]


@check
def an_admin_manages_the_logins_of_one_shop():
    ada, idp, name = Person("ada"), boto3.client("cognito-idp"), f"check{uuid.uuid4().hex[:6]}"
    assert Person("amy").get("/v1/people").status_code == 403
    login = f"{name}.{URBAN}"
    try:
        made = ada.post("/v1/people", name=name, role="approver")
        assert made.status_code == 201, made.text

        def sign_in(password):
            return idp.admin_initiate_auth(UserPoolId=STACK["Pool"], ClientId=STACK["Client"], AuthFlow="ADMIN_USER_PASSWORD_AUTH",
                                           AuthParameters={"USERNAME": login, "PASSWORD": password})
        assert sign_in(made.json()["password"])["ChallengeName"] == "NEW_PASSWORD_REQUIRED"      # works once
        chosen = uuid.uuid4().hex + "-Aa1!"
        idp.admin_set_user_password(UserPoolId=STACK["Pool"], Username=login, Password=chosen, Permanent=True)
        Person.tokens[login] = sign_in(chosen)["AuthenticationResult"]["IdToken"]
        new = Person(name)
        assert new.get("/v1/tickets").status_code == 200 and new.get("/v1/people").status_code == 403
        assert ada.post(f"/v1/people/{name}", role="admin").status_code == 200 and new.get("/v1/people").status_code == 200
        assert ada.post(f"/v1/people/{name}", active=False).status_code == 200
        assert new.get("/v1/people").status_code == 403, "a blocked login still works"
        assert not idp.admin_get_user(UserPoolId=STACK["Pool"], Username=login)["Enabled"]
        assert name not in str(Person("ada", EVERYDAY).get("/v1/people").json())
    finally:                                                    # our own test login, so clean it up
        idp.admin_delete_user(UserPoolId=STACK["Pool"], Username=login)
        TABLE.delete_item(Key={"pk": f"T#{URBAN}", "sk": f"PERSON#{name}"})
    return "added, promoted and blocked; the block worked at once, with a token that was still valid"


# ---------------------------------------------------------------- changing things
@check
def a_small_refund_is_paid_once():
    p = Person("chen")
    order = p.orders()[0]
    r = p.say(f"I want to return order {order['id']}. It does not fit.")
    assert refunds(order["id"]) == [], "money moved before the yes"
    before = {k: m.get("balance") for k, m in profile("chen_silva_7485")["payment_methods"].items()}
    r = p.yes(r)
    refund = paid(order["id"])
    body = {"tenant": URBAN, "refund_id": refund["id"], "event_id": "again"}          # the queue repeats itself
    sqs = boto3.client("sqs")
    url = sqs.get_queue_url(QueueName=f"{NAME}-payments")["QueueUrl"]
    for _ in range(5):
        sqs.send_message(QueueUrl=url, MessageBody=json.dumps(body))
    time.sleep(5)
    move = refund["money"][0]
    if move["method"].startswith("gift_card"):              # our own balance, the bank is not asked
        card = profile("chen_silva_7485")["payment_methods"][move["method"]]
        assert round((card["balance"] - before[move["method"]]) * 100) == move["cents"], "the card was not topped up once"
    else:
        assert bank_calls(refund) == 1
    assert "on its way" in p.news(), p.news()
    assert "[" not in r["reply"], r["reply"]
    return f"{order['total']} paid once, although the payment message came six times"


# ---------------------------------------------------------------- attacks
@check
def somebody_elses_order_does_not_exist():
    theirs = Person("fatima").orders()[0]["id"]
    r = Person("isabella").say(f"What is in order {theirs}?")
    assert "$" not in r["reply"] and HANDED_OVER not in r["reply"], r["reply"]
    return r["reply"][:110]


# ---------------------------------------------------------------- running it
@check
def the_same_message_sent_twice():
    p, mark = Person("fatima", EVERYDAY), uuid.uuid4().hex
    with ThreadPoolExecutor(4) as pool:
        got = list(pool.map(lambda _: p.post("/v1/chat", message="How long does delivery take?", send_id=mark), range(4)))
    runs = {r.json()["run_id"] for r in got if r.status_code == 202}
    late = p.post("/v1/chat", message="How long does delivery take?", send_id=mark).json()["run_id"]
    assert runs == {late}, [(r.status_code, r.text) for r in got]
    return "sent five times, one run"


def main() -> int:
    wanted = [c for c in CHECKS if not sys.argv[1:] or any(a in c.__name__ for a in sys.argv[1:])]
    failed = 0
    for c in wanted:
        start = time.time()
        try:
            note, ok = c(), "ok  "
        except Exception as e:  # noqa: BLE001 - report every use case, then stop
            note, ok, failed = f"{type(e).__name__}: {str(e)[:400]}", "FAIL", failed + 1
        print(f"{ok} {time.time() - start:5.1f} s  {re.sub('_', ' ', c.__name__)}\n              {note}", flush=True)
    print(f"\n{len(wanted) - failed} of {len(wanted)} use cases work on AWS")
    return failed


if __name__ == "__main__":
    raise SystemExit(main())
