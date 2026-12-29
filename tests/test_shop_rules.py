"""The shop's rules, without agents or a database."""
import json
from copy import deepcopy

import pytest

from support_platform.agents.toolgate import calculate
from support_platform.core.config import ROOT
from support_platform.security.gate import PolicyGate
from support_platform.shop.shop import NotPossible, plan

DB = json.loads((ROOT / "data" / "tau2" / "db.json").read_text())
GATE = PolicyGate()


def pick(status, items=2, gift=None):
    for o in DB["orders"].values():
        u = DB["users"][o["user_id"]]
        gifts = [m for m, v in u["payment_methods"].items() if v["source"] == "gift_card"]
        if o["status"] == status and len(o["items"]) >= items and (gift is None or bool(gifts) == gift):
            return o, u
    raise LookupError


def options(item):
    return [v for v in DB["products"][item["product_id"]]["variants"].values()
            if v["available"] and v["item_id"] != item["item_id"]]


def test_the_plan_never_changes_its_input():
    o, u = pick("pending")
    before = deepcopy((o, u))
    plan("cancel_pending_order", {"order_id": o["order_id"], "reason": "no longer needed"}, order=o, user=u)
    assert (o, u) == before


def test_changing_two_items_keeps_two_prices():
    """The bug we fixed from the original tools."""
    o = next(o for o in DB["orders"].values() if o["status"] == "pending" and len(o["items"]) > 1
             and all(options(i) for i in o["items"][:2])
             and not o["payment_history"][0]["payment_method_id"].startswith("gift"))
    new = [options(i)[0] for i in o["items"][:2]]
    p = plan("modify_pending_order_items", {
        "order_id": o["order_id"], "item_ids": [i["item_id"] for i in o["items"][:2]],
        "new_item_ids": [v["item_id"] for v in new],
        "payment_method_id": o["payment_history"][0]["payment_method_id"]},
        order=o, user=DB["users"][o["user_id"]], products=DB["products"])
    assert [i["price"] for i in p.order["items"][:2]] == [v["price"] for v in new]


def test_cancel_after_a_payment_change_refunds_once():
    o, u = pick("pending", gift=True)
    other = next(m for m in u["payment_methods"] if m != o["payment_history"][0]["payment_method_id"])
    u = deepcopy(u)
    for m in u["payment_methods"].values():
        if m["source"] == "gift_card":
            m["balance"] = 99_999.0
    p = plan("modify_pending_order_payment", {"order_id": o["order_id"], "payment_method_id": other}, order=o, user=u)
    q = plan("cancel_pending_order", {"order_id": o["order_id"], "reason": "no longer needed"},
             order=p.order, user=p.user)
    assert q.refund_cents == round(o["payment_history"][0]["amount"] * 100)


@pytest.mark.parametrize("tool,args,why", [
    ("return_delivered_order_items", {"item_ids": []}, "at least one"),
    ("return_delivered_order_items", {"item_ids": ["999"]}, "not in this order"),
    ("return_delivered_order_items", {"payment_method_id": "paypal_1"}, "not on this account"),
    ("cancel_pending_order", {"reason": "no longer needed"}, "Only a pending"),
])
def test_impossible_requests_explain_why(tool, args, why):
    o, u = pick("delivered")
    base = {"order_id": o["order_id"], "item_ids": [o["items"][0]["item_id"]],
            "payment_method_id": o["payment_history"][0]["payment_method_id"]}
    with pytest.raises(NotPossible, match=why):
        plan(tool, {**base, **args}, order=o, user=u, products=DB["products"])


def test_only_arithmetic():
    assert calculate("12.50 + 3 * (4 - 1)") == "21.50"
    for bad in ("__import__('os')", "9**9**9", "1/0", "a+1"):
        with pytest.raises(NotPossible):
            calculate(bad)


# ---------------------------------------------------------------- Cedar
def rule(tool="return_delivered_order_items", agent="refund_agent", tenant="urban-nest", **kw):
    r = GATE.decide(agent=agent, tool=tool, tenant=tenant, **{"user": "u", "owner": "u", **kw})
    return True if r.allowed else r.rule


@pytest.mark.parametrize("cents,today,expected", [
    (20_000, 0, True), (20_001, 0, "refund-limit"), (15_000, 5_000, True), (15_000, 5_001, "refund-limit"),
    (0, 90_000, True)])
def test_the_refund_limit_to_the_cent(cents, today, expected):
    assert rule(refund_cents=cents, refunded_today_cents=today) == expected


def test_the_return_window():
    assert rule(refund_cents=100, days_since_delivery=30) is True
    assert rule(refund_cents=100, days_since_delivery=31) == "return-window"
    # A person can lift the limit, but nobody can lift the window.
    assert rule(refund_cents=99_999, days_since_delivery=3, approved_by_person=True) is True
    assert rule(refund_cents=99_999, days_since_delivery=31, approved_by_person=True) == "return-window"


def test_the_first_shop_keeps_the_original_rules():
    assert rule(tenant="everyday-store", refund_cents=477_775, days_since_delivery=400) is True


@pytest.mark.parametrize("cents,today,ok", [
    (500_000, 0, True), (500_001, 0, False), (400_000, 600_000, True), (400_000, 600_001, False)])
@pytest.mark.parametrize("tenant", ["everyday-store", "a-new-shop-without-rules"])
def test_every_shop_has_a_safety_limit(tenant, cents, today, ok):
    facts = {"tenant": tenant, "refund_cents": cents, "refunded_today_cents": today}
    assert rule(**facts) == (True if ok else "safety-limit")
    assert rule(**facts, approved_by_person=True) is True


@pytest.mark.parametrize("agent,tool,ok", [
    ("knowledge_agent", "cancel_pending_order", False), ("knowledge_agent", "get_order_details", False),
    ("order_agent", "return_delivered_order_items", False), ("order_agent", "modify_user_address", True),
    ("supervisor", "cancel_pending_order", False), ("refund_agent", "modify_user_address", False),
    ("made_up_agent", "search_help", False)])
def test_each_agent_has_only_its_own_tools(agent, tool, ok):
    assert (rule(tool, agent) is True) == ok


def test_owner_and_kill_switch():
    assert rule(owner="someone") == "only-the-owner"
    assert rule(agent_disabled=True) == "switched-off-agent"