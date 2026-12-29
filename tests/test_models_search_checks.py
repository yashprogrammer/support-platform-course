"""The search."""


from support_platform.knowledge.search import split


# ---------------------------------------------------------------- search
def test_every_section_becomes_a_chunk():
    chunks = split("x", "# Returns\nIntro.\n## Window\n30 days.\n## Cost\nFree.")
    assert [(c["title"], c["text"]) for c in chunks] == [("Returns: Window", "30 days."), ("Returns: Cost", "Free.")]
    assert split("x", "<!-- audience: staff -->\n# Secret\n## A\nb")[0]["audience"] == "staff"


def test_each_shop_sees_only_its_own_articles(shop):
    urban = shop.p.search.find("urban-nest", "How many days do I have to return an item?")
    other = shop.p.search.find("everyday-store", "How many days do I have to return an item?")
    assert any("30 days" in h.text for h in urban) and not any("30 days" in h.text for h in other)


def test_staff_articles_never_reach_a_customer(shop):
    q = "internal review score limit warning signs for refunds fraud guide"
    assert all(h.doc != "internal-fraud-guide" for h in shop.p.search.find("urban-nest", q, best=50))
    assert shop.p.search.find("urban-nest", q, audience="staff")[0].doc == "internal-fraud-guide"

