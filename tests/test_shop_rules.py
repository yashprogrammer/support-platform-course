"""The shop's rules, without agents or a database."""
import json
from copy import deepcopy

import pytest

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


def test_the_plan_never_changes_its_input():
    o, u = pick("pending")
    before = deepcopy((o, u))
    plan("cancel_pending_order", {"order_id": o["order_id"], "reason": "no longer needed"}, order=o, user=u)
    assert (o, u) == before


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

