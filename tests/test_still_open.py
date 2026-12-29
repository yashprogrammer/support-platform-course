"""What this version still gets wrong, on purpose. A test here PASSES while the
problem is there. A later branch removes the problem, and its test."""
import logging

import pytest

from support_platform.core import clock
from support_platform.core.ports import Put

RETURN = "return_delivered_order_items"
CARD = "4242 4242 4242 4242"


class PowerCut(BaseException):
    """The process is gone: no error handling, no clean-up."""


def power_cut(*a, **k):
    raise PowerCut


def crash_once(shop, point):
    f = shop.p.faults
    f.crash_at, f.die, f.marker = point, power_cut, type(f.marker)(f"{shop.p.cfg.sqlite_path}.{point}")


@pytest.fixture
def agreed(shop):
    """A refund of $99.00 to a credit card. The customer has said yes."""
    order = next(o for o in shop.orders() if o["payment_history"][0]["payment_method_id"].startswith("credit"))
    order["items"] = [{**order["items"][0], "price": 99.0}]
    shop.table.write(Put(order))
    run = shop.ask(f"I want to return order {order['order_id']}")
    shop.p.runs.answer(run, True)
    return shop


def later(shop):
    clock.travel(60)
    shop.worker.sweep()
    shop.worker.drain()


def test_a_retry_pays_twice(agreed):
    """Solved in 12 Pay once. The bank paid, then we crashed before we wrote it down."""
    crash_once(agreed, "after_provider_paid")
    with pytest.raises(PowerCut):
        agreed.worker.drain()
    later(agreed)
    assert [b["cents"] for b in agreed.bank()] == [9_900, 9_900]


def test_a_crash_in_between_forgets_the_payment(agreed):
    """Solved in 12 Pay once. The refund was saved, its payment message was not."""
    crash_once(agreed, "after_refund_saved")
    with pytest.raises(PowerCut):
        agreed.worker.drain()
    later(agreed)
    assert [r["status"] for r in agreed.refunds()] == ["pending"] and agreed.bank() == []


def test_when_the_provider_is_down_the_chat_is_down(make_shop):
    """Solved in 13 Model gateway."""
    shop = make_shop(model="fake-down", decision_model="rules")
    r = shop.ask(f"Where is order {shop.orders()[0]['order_id']}?")
    assert "delivered" not in r.get("reply", "")


def test_a_card_number_ends_up_in_the_log(shop, caplog):
    """Solved in 16 Tracing and audit."""
    with caplog.at_level(logging.INFO):
        shop.ask(f"hello, my card is {CARD}")
    assert CARD in caplog.text
