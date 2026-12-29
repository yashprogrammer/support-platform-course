"""Refunds: only what is allowed."""

import pytest

from support_platform.core import clock
from support_platform.core.ports import Put

RETURN = "return_delivered_order_items"


def all_items(order):
    return {"order_id": order["order_id"], "payment_method_id": "credit_card_1565124"
            if order["payment_history"][0]["payment_method_id"].startswith("credit") else "gift_card_7250692",
            "item_ids": [i["item_id"] for i in order["items"]]}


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
    assert shop.call(token, RETURN, **second).startswith("DENIED")
    clock.travel(clock.DAY + 60)                               # a day later it counts from zero
    token, _ = shop.acting()
    assert shop.call(token, RETURN, **second).startswith("DONE")


def test_a_refund_is_written_down(shop):
    order = shop.orders()[0]
    token, _ = shop.acting()
    assert shop.call(token, RETURN, **all_items(order)).startswith("DONE")
    [refund] = shop.refunds()
    assert (refund["cents"], refund["order_id"]) == (4_600, order["order_id"])
    assert shop.order(order["order_id"])["status"] == "return requested"


def test_above_the_limit_is_refused(shop):
    token, _ = shop.acting()
    assert shop.call(token, RETURN, **all_items(shop.orders()[1])).startswith("DENIED")       # $241.06
    assert shop.refunds() == []