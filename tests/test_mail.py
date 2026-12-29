"""Emails over MCP, against a pretend Resend that runs inside the test."""
from contextlib import asynccontextmanager

import anyio
import pytest
from mcp import types
from mcp.server.lowlevel import Server
from mcp.shared.memory import create_client_server_memory_streams

from support_platform.integrations import mail
from support_platform.integrations.mail import AFTER, TEXTS, Mailer, email
from support_platform.integrations.outside import OutsideChanged, OutsideDown

TEXT = {"type": "string"}
SCHEMA = {"type": "object", "required": ["to", "from"], "properties": {
    "from": TEXT, "to": {"type": "array", "items": TEXT}, "subject": TEXT, "text": TEXT, "html": TEXT, "idempotencyKey": TEXT}}


class PretendResend(Mailer):
    """The real client. Only the network is replaced."""
    refuse, schema = False, SCHEMA

    def __init__(self, shop):
        super().__init__("https://mail.example/mcp", "a-key", "inbox@example.com", "shop@example.com",
                         "https://shop.example", shop.p.audit)
        self.sent = {}

    @asynccontextmanager
    async def _connect(self):
        server = Server("pretend-resend")

        @server.list_tools()
        async def tools():
            return [types.Tool(name="send-email", description="Any words", inputSchema=self.schema)]

        @server.call_tool()
        async def call(name, args):
            if self.refuse:
                raise ValueError("daily limit reached")
            self.sent[args["idempotencyKey"]] = args         # the same key again is the same email
            return [types.TextContent(type="text", text="Email sent successfully!")]

        async with create_client_server_memory_streams() as (ours, theirs), anyio.create_task_group() as tg:
            tg.start_soon(lambda: server.run(*theirs, server.create_initialization_options()))
            yield ours
            tg.cancel_scope.cancel()


@pytest.fixture
def box(shop, monkeypatch):
    """The shop with email switched on."""
    pins = shop.p.mailer.fingerprint(types.Tool(name="send-email", inputSchema=SCHEMA))
    monkeypatch.setattr(mail.Outside, "ask", _with_pin(mail.Outside.ask, pins))
    shop.p.mailer = PretendResend(shop)
    return shop


def _with_pin(ask, pin):
    import json
    from unittest.mock import patch

    def asked(self, args):
        with patch("support_platform.integrations.outside.FILE") as f:
            f.read_text.return_value = json.dumps({self.pin: pin})
            return ask(self, args)
    return asked


def subjects(shop):
    return [m["subject"] for m in shop.p.mailer.sent.values()]


def cancel_one(shop):
    order = next(o for o in shop.table.query("T#urban-nest", "ORDER#")
                 if o["status"] == "pending" and sum(i["price"] for i in o["items"]) < 150)
    token, run = shop.acting(user_id=order["user_id"])
    got = shop.call(token, "cancel_pending_order", order_id=order["order_id"], reason="no longer needed")
    return order, run, got


def test_a_cancelled_order_sends_an_email(box):
    order, run, got = cancel_one(box)
    assert got.startswith("DONE") and not box.p.mailer.sent                 # saved first, sent later
    box.worker.drain()
    assert f"Order {order['order_id']} is cancelled" in subjects(box)
    assert "emailed the customer" in [e["what"] for e in box.p.audit.entries("urban-nest", run["conversation_id"])]


def test_the_provider_gets_no_private_data(box):
    order, _, _ = cancel_one(box)
    box.worker.drain()
    assert box.p.mailer.sent
    user = box.user(user_id=order["user_id"])
    private = [user["email"], user["name"]["first_name"], user["name"]["last_name"], user["address"]["address1"], user["user_id"]]
    for m in box.p.mailer.sent.values():
        assert set(m) == set(Mailer.inputs)
        assert m["to"] == ["inbox@example.com"]
        assert not [v for v in private if v.lower() in str(m).lower()]


def test_the_same_note_twice_is_one_email(box):
    note = email("urban-nest", "c1", "reply").item["body"]
    box.p.mailer.deliver(note)
    box.p.mailer.deliver(note)
    assert len(box.p.mailer.sent) == 1


def test_a_refused_change_sends_nothing(box):
    token, _ = box.acting()
    theirs = box.orders(user_id="fatima_anderson_7445")[0]["order_id"]
    box.call(token, "cancel_pending_order", order_id=theirs, reason="no longer needed")
    box.worker.drain()
    assert not box.p.mailer.sent


def test_a_broken_provider_does_not_stop_the_change(box):
    box.p.mailer.refuse = True
    order, _, got = cancel_one(box)
    assert got.startswith("DONE") and box.order(order["order_id"])["status"] == "cancelled"
    with pytest.raises(OutsideDown):                                        # the queue tries again, then parks it
        box.p.mailer.deliver(email("urban-nest", "c1", "reply").item["body"])


def test_a_changed_tool_is_refused_but_new_wording_is_not(box):
    note = email("urban-nest", "c1", "reply").item["body"]
    more = {**SCHEMA, "properties": {**SCHEMA["properties"], "context": TEXT}}
    box.p.mailer.schema = more                                              # one more optional input
    box.p.mailer.deliver(note)
    box.p.mailer.schema = {**more, "required": ["to", "from", "customerName"]}   # it wants more data
    with pytest.raises(OutsideChanged):
        box.p.mailer.deliver(note)


def test_one_email_when_staff_answer_not_one_per_line(box):
    run = box.ask("What is your return policy?")
    c = box.conversation(run)
    box.p.helpdesk.ask(c)
    for line in ("Hello!", "One moment."):
        box.p.helpdesk.reply(box.staff(), c["id"], line)
    box.worker.drain()
    assert subjects(box) == ["You have a reply from our team"]
    box.p.helpdesk.write(c, "Thank you, and the parcel?")
    box.p.helpdesk.reply(box.staff(), c["id"], "It arrives tomorrow.")
    box.worker.drain()
    assert len(subjects(box)) == 2


def test_without_a_key_nothing_is_sent_and_nothing_breaks(shop, monkeypatch):
    monkeypatch.setattr(shop.p.mailer, "ask", lambda args: pytest.fail("an email was sent"))
    cancel_one(shop)
    shop.worker.drain()
    assert shop.p.storage.queue.depth("events") == 0


def test_every_text_can_be_filled_in():
    for kind in TEXTS:
        email("urban-nest", "c1", kind, order="#W1", amount="$5.00")
    assert set(AFTER.values()) <= set(TEXTS)
