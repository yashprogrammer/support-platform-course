"""Refunds: only what is allowed."""


RETURN = "return_delivered_order_items"


def all_items(order):
    return {"order_id": order["order_id"], "payment_method_id": "credit_card_1565124"
            if order["payment_history"][0]["payment_method_id"].startswith("credit") else "gift_card_7250692",
            "item_ids": [i["item_id"] for i in order["items"]]}


def test_a_refund_is_written_down(shop):
    order = shop.orders()[0]
    token, _ = shop.acting()
    assert shop.call(token, RETURN, **all_items(order), amount=46.0).startswith("DONE")
    [refund] = shop.refunds()
    assert (refund["cents"], refund["order_id"]) == (4_600, order["order_id"])
    assert shop.order(order["order_id"])["status"] == "return requested"