"""The shop's rules, without agents or a database."""
import json
from copy import deepcopy

import pytest

from support_platform.agents.toolgate import calculate
from support_platform.core.config import ROOT
from support_platform.shop.shop import NotPossible, plan

DB = json.loads((ROOT / "data" / "tau2" / "db.json").read_text())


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

