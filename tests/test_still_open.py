"""What this version still gets wrong, on purpose. A test here PASSES while the
problem is there. A later branch removes the problem, and its test."""
import logging

RETURN = "return_delivered_order_items"
CARD = "4242 4242 4242 4242"


def test_a_card_number_ends_up_in_the_log(shop, caplog):
    """Solved in 16 Tracing and audit."""
    with caplog.at_level(logging.INFO):
        shop.ask(f"hello, my card is {CARD}")
    assert CARD in caplog.text
