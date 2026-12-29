"""What this version still gets wrong, on purpose. A test here PASSES while the
problem is there. A later branch removes the problem, and its test."""
import logging
import time

from langchain_core.messages import AIMessage

from support_platform.app.api import create_app

RETURN = "return_delivered_order_items"
CARD = "4242 4242 4242 4242"


def test_the_customer_waits_for_the_model(make_shop):
    """Solved in 10 Queue: then the request ends at once."""
    class Slow:
        def bind_tools(self, tools, **k):
            return self

        def invoke(self, messages, **k):
            time.sleep(1)
            return AIMessage("Hello!")
    from fastapi.testclient import TestClient
    shop = make_shop(model_factory=lambda name: Slow())
    with TestClient(create_app(shop.p)) as api:
        api.shop, start = shop, time.monotonic()
        from test_api import send
        assert send(api, "hello").status_code == 202
        assert time.monotonic() - start >= 1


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
