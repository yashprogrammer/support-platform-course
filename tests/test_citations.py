"""An answer names its sources, and only real ones."""
from support_platform.core.config import ROOT
from support_platform.knowledge import citations

ARTICLES = "\n".join(p.read_text() for p in (ROOT / "data/shops/urban-nest/docs").glob("*.md"))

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


def last(shop, run):
    return shop.table.query(f"T#urban-nest#C#{run['conversation_id']}", "MSG#")[-1]


def test_the_customer_can_read_the_article_also_from_the_cache(shop):
    q = "What is your return policy?"
    first = last(shop, shop.ask(q))
    assert first["sources"] and all(f"[{s['title']}]" in first["text"] for s in first["sources"])
    assert shop.p.search.cached("urban-nest", q)
    assert last(shop, shop.ask(q))["sources"] == first["sources"]


def test_sources_also_arrive_through_the_agents(shop):
    run = shop.ask("How long is the warranty on my order?")
    assert "search_help" in [e["text"] for e in shop.events(run, "tool_result")]           # the agents did the search
    m = last(shop, run)
    assert m["sources"] and f"[{m['sources'][0]['title']}]" in m["text"]
    assert m["sources"][0]["text"] in ARTICLES                                              # the shop's own words
