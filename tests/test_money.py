"""Refunds and approvals: never lost, never paid twice, never too much."""
import threading

import pytest

from support_platform.agents.toolgate import LeaseLost
from support_platform.core import clock
from support_platform.core.journal import story
from support_platform.core.ports import Check, Put
from support_platform.security.identity import NotAllowed
from support_platform.shop.shop import NotPossible

RETURN = "return_delivered_order_items"


def all_items(order):
    return {"order_id": order["order_id"], "payment_method_id": "credit_card_1565124"
            if order["payment_history"][0]["payment_method_id"].startswith("credit") else "gift_card_7250692",
            "item_ids": [i["item_id"] for i in order["items"]]}


def test_the_same_refund_five_times_pays_once(shop):
    token, run = shop.acting()
    args = all_items(shop.orders()[0])
    answers = {shop.call(token, RETURN, **args) for _ in range(5)}
    assert len(answers) == 1 and answers.pop().startswith("DONE")
    shop.worker.drain()
    assert len(shop.refunds()) == 1 and shop.refunds()[0]["status"] == "paid"


def test_payment_message_delivered_twice_pays_once(shop):
    r = shop.answer(shop.ask(f"I want to return order {shop.orders()[1]['order_id']}"))
    a = shop.approvals()[0]                                   # $241 is above the limit
    shop.p.approvals.decide(shop.staff(), a["id"], True)
    shop.worker.drain()
    refund = shop.refunds()[0]
    before = shop.user()["payment_methods"]
    for _ in range(3):
        shop.worker.do_payment({"tenant": "urban-nest", "refund_id": refund["id"]})
        shop.worker.do_event({"type": "approved", "tenant": "urban-nest", "id": a["id"]})
    assert len(shop.refunds()) == 1 and len(shop.bank()) <= 1
    assert shop.user()["payment_methods"] == before
    assert sum("on its way" in m for m in shop.chat(r)) == 1


def test_gift_card_return_credits_the_card_once(shop):
    before = shop.user()["payment_methods"]["gift_card_7250692"]["balance"]
    token, _ = shop.acting()
    shop.call(token, RETURN, **all_items(shop.orders()[0]))
    assert shop.user()["payment_methods"]["gift_card_7250692"]["balance"] == before      # not yet
    shop.worker.drain()
    assert round(shop.user()["payment_methods"]["gift_card_7250692"]["balance"] - before, 2) == 46.0


def test_the_model_cannot_choose_the_amount(shop):
    """No tool even accepts an amount."""
    for t in shop.p.team.tools.values():
        assert not {"amount", "price", "refund"} & set(t.tool_call_schema.model_json_schema().get("properties", {}))


@pytest.fixture
def two_refunds(shop):
    """$90.00 and $147.05: each is under the $200 limit, together they are not."""
    small, medium = shop.orders()[:2]
    small["items"][0]["price"] = 90.0
    shop.table.write(Put(small))
    part = max(medium["items"], key=lambda i: i["price"])
    return [all_items(small), {**all_items(medium), "item_ids": [part["item_id"]]}]


def test_splitting_a_refund_does_not_beat_the_limit(shop, two_refunds):
    first, second = two_refunds
    token, _ = shop.acting()
    assert shop.call(token, RETURN, **first).startswith("DONE")
    assert shop.call(token, RETURN, **second).startswith("NEEDS APPROVAL")
    clock.travel(clock.DAY + 60)                               # a day later it counts from zero
    token, _ = shop.acting()
    assert shop.call(token, RETURN, **second).startswith("DONE")


def test_two_refunds_at_the_same_moment_cannot_pass_the_limit_together(shop, two_refunds):
    """Both pass every check, then save at once. The daily total is part of the
    transaction, so the slower one has to read again and is sent to a person."""
    tokens = [shop.acting()[0] for _ in two_refunds]
    barrier, out = threading.Barrier(2), []

    def go(token, args):
        def confirm(q):
            barrier.wait(5)
            return {"yes": True, "plan": q["plan"]}
        out.append(shop.p.gate.call(token, RETURN, args, confirm))
    ts = [threading.Thread(target=go, args=x) for x in zip(tokens, two_refunds, strict=True)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert sorted(o.split(":")[0] for o in out) == ["DONE", "NEEDS APPROVAL"]
    assert sum(r["cents"] for r in shop.refunds()) <= 20_000


def test_refund_and_event_are_saved_together_or_not_at_all(shop, monkeypatch):
    """Make the last operation of the transaction fail, after the refund and
    the order were already written inside it."""
    token, run = shop.acting()
    order, real = shop.orders()[0], shop.table.write

    def write(*ops):
        if any(isinstance(o, Put) and o.item["sk"].startswith("REFUND#") for o in ops):
            ops = (*ops, Check(run["pk"], "RUN", {"epoch": 999}))
        real(*ops)
    monkeypatch.setattr(shop.table, "write", write)
    assert shop.call(token, RETURN, **all_items(order)).startswith("UNAVAILABLE")
    monkeypatch.undo()
    assert shop.refunds() == [] and shop.order(order["order_id"])["status"] == "delivered"
    assert not [e for e in shop.table.query("OUTBOX") if e["queue"] == "payments"]


def test_bank_down_then_up(shop):
    shop.p.payments.provider.fail_times = 2
    shop.p.storage.queue.visibility = 0                        # retry at once
    r = shop.answer(shop.ask(f"I want to return order {shop.orders()[2]['order_id']}"))
    shop.p.approvals.decide(shop.staff(), shop.approvals()[0]["id"], True)
    shop.worker.drain()
    assert shop.refunds()[0]["status"] == "paid" and len(shop.bank()) == 1
    assert "on its way" in shop.chat(r)[-1]


def test_saying_no_changes_nothing(shop):
    o = shop.orders()[0]
    r = shop.answer(shop.ask(f"I want to return order {o['order_id']}"), yes=False)
    assert "not changed anything" in r["reply"]
    assert shop.order(o["order_id"])["status"] == "delivered" and shop.refunds() == []


def test_the_yes_covers_only_what_was_shown(shop):
    token, _ = shop.acting()
    out = shop.p.gate.call(token, RETURN, all_items(shop.orders()[0]), lambda q: {"yes": True, "plan": "another plan"})
    assert out.startswith("NOT DONE: the details changed") and shop.refunds() == []


def test_a_worker_that_lost_its_lease_cannot_save(shop):
    token, run = shop.acting()
    order = shop.orders()[0]

    def slow(q):                                               # paused so long that another worker took over
        clock.travel(3600)
        shop.p.runs.recover()
        assert shop.p.runs.claim("urban-nest", run["id"])["epoch"] == 2
        return {"yes": True, "plan": q["plan"]}
    with pytest.raises(LeaseLost):
        shop.p.gate.call(token, RETURN, all_items(order), slow)
    assert shop.refunds() == [] and shop.order(order["order_id"])["status"] == "delivered"


# ---------------------------------------------------------------- approvals
@pytest.fixture
def pending(shop):
    shop.run = shop.answer(shop.ask(f"I want to return order {shop.orders()[2]['order_id']}"))
    shop.approval = shop.approvals()[0]
    return shop


def test_nothing_moves_before_the_decision(pending):
    assert pending.run["outcome"] == "waiting" and pending.refunds() == []
    assert pending.order(pending.approval["args"]["order_id"])["status"] == "delivered"


def test_approve(pending):
    pending.p.approvals.decide(pending.staff(), pending.approval["id"], True)
    pending.worker.drain()
    assert pending.refunds()[0]["cents"] == 163_575 and pending.refunds()[0]["approved_by"] == "amy"
    assert pending.bank()[0]["cents"] == 163_575
    assert "approved" in pending.chat(pending.run)[-2]


def test_reject_needs_a_reason_and_tells_the_customer(pending):
    with pytest.raises(NotPossible, match="reason"):
        pending.p.approvals.decide(pending.staff(), pending.approval["id"], False)
    pending.p.approvals.decide(pending.staff(), pending.approval["id"], False, "The tablet was used.")
    pending.worker.drain()
    assert "The tablet was used." in pending.chat(pending.run)[-1] and pending.refunds() == []


def test_who_may_decide(pending):
    decide = pending.p.approvals.decide
    for who in (pending.staff("chen_silva_7485", "approver"), pending.staff("bob", "customer"), pending.staff("ada", "admin")):
        with pytest.raises(NotAllowed):
            decide(who, pending.approval["id"], True)
    with pytest.raises(NotPossible, match="No such"):          # an approver from the other shop
        decide(pending.staff(tenant="everyday-store"), pending.approval["id"], True)


def test_only_the_first_decision_counts(pending):
    pending.p.approvals.decide(pending.staff(), pending.approval["id"], True)
    with pytest.raises(NotPossible, match="already"):
        pending.p.approvals.decide(pending.staff("sam", "senior_approver"), pending.approval["id"], False, "no")


def test_no_answer_moves_up_to_a_senior(pending):
    assert pending.p.approvals.move_up_late_ones() == 0
    clock.travel(24 * 3600 + 60)
    assert pending.p.approvals.move_up_late_ones() == 1
    with pytest.raises(NotAllowed, match="senior"):
        pending.p.approvals.decide(pending.staff(), pending.approval["id"], True)
    pending.p.approvals.decide(pending.staff("sam", "senior_approver"), pending.approval["id"], True)
    pending.worker.drain()
    assert pending.refunds()[0]["approved_by"] == "sam"


def test_the_order_changed_while_waiting(pending):
    order = pending.order(pending.approval["args"]["order_id"])
    pending.table.write(Put({**order, "status": "exchange requested"}))
    pending.p.approvals.decide(pending.staff(), pending.approval["id"], True)
    pending.worker.drain()
    assert pending.approvals()[0]["status"] == "failed" and pending.refunds() == []
    assert "could not be carried out" in pending.chat(pending.run)[-1]


def test_audit_shows_the_story_and_notices_tampering(pending):
    pending.p.approvals.decide(pending.staff(), pending.approval["id"], True)
    pending.worker.drain()
    chain = pending.run["conversation_id"]
    audit = pending.p.audit
    assert [e["what"] for e in audit.entries("urban-nest", chain)] == [
        "needs approval", "asked for approval", "approved", "changed"]
    assert audit.intact("urban-nest", chain)
    assert story(pending.table, "urban-nest", pending.run["user_id"]).endswith("Nobody changed this log.")
    entry = audit.entries("urban-nest", chain)[2]
    pending.table.write(Put({**entry, "who": "someone else"}))
    assert not audit.intact("urban-nest", chain)
    assert story(pending.table, "urban-nest", pending.run["user_id"]).endswith("SOMEBODY CHANGED THIS LOG.")


def test_a_shop_without_its_own_limit_still_sends_a_huge_refund_to_a_person(shop):
    """Found in the governance review: this one needed only the customer's yes."""
    tenant, size = "everyday-store", lambda o: sum(i["price"] for i in o["items"])
    order = max((o for o in shop.table.query(f"T#{tenant}", "ORDER#") if o["status"] == "delivered"), key=size)
    assert size(order) > 5000
    r = shop.ask(f"I want to return order {order['order_id']}", tenant=tenant, user_id=order["user_id"])
    r = shop.answer(r)
    assert shop.refunds(tenant) == [] and len(shop.approvals(tenant)) == 1
    shop.p.approvals.decide(shop.staff(tenant=tenant), shop.approvals(tenant)[0]["id"], True)
    shop.worker.drain()
    assert len(shop.refunds(tenant)) == 1