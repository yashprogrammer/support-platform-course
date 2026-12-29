"""What this version still gets wrong, on purpose. A test here PASSES while the
problem is there. A later branch removes the problem, and its test."""
import logging

import pytest

RETURN = "return_delivered_order_items"
CARD = "4242 4242 4242 4242"


class PowerCut(BaseException):
    """The process is gone: no error handling, no clean-up."""


def power_cut(*a, **k):
    raise PowerCut


def test_a_killed_worker_loses_its_job(shop, monkeypatch):
    """Solved in 11 Crash recovery."""
    run = shop.p.runs.start("urban-nest", "chen_silva_7485", "hello")
    monkeypatch.setattr(shop.p.team.supervisor, "invoke", power_cut)
    with pytest.raises(PowerCut):
        shop.worker.drain()
    monkeypatch.undo()
    shop.worker.drain()                                                # a new worker finds nothing to do
    assert shop.p.storage.queue.depth("runs") == 0
    assert shop.p.runs.get("urban-nest", run["id"])["status"] == "running"      # for ever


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
