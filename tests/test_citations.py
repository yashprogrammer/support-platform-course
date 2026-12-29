"""An answer names its sources, and only real ones."""
from support_platform.knowledge import citations

FOUND = [{"title": "Shipping: Delivery time", "text": "2 to 4 business days."},
         {"title": "Gift cards: Expiry", "text": "24 months."}]


def test_a_made_up_source_is_removed():
    text, sources = citations.check(
        "It takes 2 to 4 days [shipping: delivery time]. Refunds are instant [Refunds: Instant money].", FOUND)
    assert text == "It takes 2 to 4 days [Shipping: Delivery time]. Refunds are instant."
    assert sources == FOUND[:1]


def test_labels_for_private_data_are_left_alone():
    assert citations.check("Sent to [credit card 1].", FOUND) == ("Sent to [credit card 1].", [])


def test_two_sources_in_one_mark():
    text, sources = citations.check("Yes [Gift cards: Expiry; Shipping: Delivery time].", FOUND)
    assert text == "Yes [Gift cards: Expiry] [Shipping: Delivery time]." and [s["title"] for s in sources] == [
        "Gift cards: Expiry", "Shipping: Delivery time"]

