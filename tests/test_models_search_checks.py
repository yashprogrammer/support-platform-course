"""The search and the decision checks."""

import pytest
from langchain_core.messages import AIMessage

from support_platform.ai.checks import CAREFUL, Checks, SupportRules
from support_platform.knowledge.search import split


class Broken(SupportRules):
    def _classify(self, state, questions):
        raise ConnectionError("down")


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


def test_no_evidence_means_no_answer(shop):
    r = shop.ask("Do you sell spare parts for tractors?")
    assert r["outcome"] == "person" and "could not find" in r["reply"]


# ---------------------------------------------------------------- decision checks
def test_the_backup_answers_when_the_main_model_is_down():
    assert Checks(Broken(), SupportRules()).intake("What is your return policy?") == "faq"


def test_both_down_means_the_careful_answer():
    c = Checks(Broken(), Broken())
    assert {k: c.ask(k, {"text": "x"}).value for k in CAREFUL} == CAREFUL


def test_risk_check_down_sends_the_refund_to_a_person(make_shop):
    class OnlyRiskDown(SupportRules):
        def _action_risk(self, s):
            raise ConnectionError
    shop = make_shop(checks=Checks(OnlyRiskDown()))
    r = shop.answer(shop.ask(f"I want to return order {shop.orders()[0]['order_id']}"))
    assert r["outcome"] == "waiting" and shop.approvals() and shop.refunds() == []


def test_an_unsure_model_counts_as_careful():
    class Unsure(SupportRules):
        def _classify(self, state, questions):
            from langchain_core.decisions import ClassifierResponse

            from support_platform.ai.decisions import choice_answer
            return ClassifierResponse(model="m", answers={
                k: choice_answer(list(q.criteria), "faq", 0.4) for k, q in questions.items()})
    assert Checks(Unsure()).intake("hi") == "person"


def test_an_invented_amount_is_caught_and_a_person_takes_over(make_shop):
    """The model claims a refund that never happened, twice."""
    class Liar:
        def bind_tools(self, tools=(), **k):
            return self

        def invoke(self, messages, **k):
            return AIMessage("Your refund of $999.00 has been issued.")
    shop = make_shop(model_factory=lambda name: Liar())
    r = shop.ask("Where is my refund?")
    assert r["outcome"] == "person" and "$999" not in "".join(shop.chat(r))


def test_one_bad_answer_is_rewritten(make_shop):
    replies = ["Your refund of $999.00 has been issued.", "I do not see a refund on your account."]

    class Learner:
        def bind_tools(self, tools=(), **k):
            return self

        def invoke(self, messages, **k):
            return AIMessage(replies.pop(0))
    shop = make_shop(model_factory=lambda name: Learner())
    r = shop.ask("Where is my refund?")
    assert r["reply"] == "I do not see a refund on your account." and r["outcome"] == "resolved"


def test_a_reply_in_blocks_reaches_the_customer_as_plain_text(make_shop):
    """Newer OpenAI models answer with a list of blocks, not one string."""
    class Blocks:
        def bind_tools(self, tools, **k):
            return self

        def invoke(self, messages, **k):
            return AIMessage([{"type": "text", "text": "Hello, how can I help?", "annotations": []}])
    shop = make_shop(model_factory=lambda name: Blocks())
    assert shop.ask("hello there")["reply"] == "Hello, how can I help?"


@pytest.mark.parametrize("reply, wrong", [
    ("You get $46.00 back for order #W1.", set()),
    ("You get $46 back.", set()),
    ("Together that is $146.50.", set()),                       # 46.00 + 100.50, both really done
    ("You get $56.00 back.", {"56"}),
    ("Order #W2 is on its way.", {"#W2"}),
    ("You have 90 days to return it.", {"90"}),
    ("The laptop costs $2,609.37.", set())])
def test_numbers_in_a_reply_are_checked_in_code(reply, wrong):
    from support_platform.ai.checks import wrong_numbers
    evidence = '{"order_id": "#W1", "price": 46.0, "laptop": 2609.37} Returns within 30 days.'
    done = ["DONE: Return Cup from order #W1 and refund $46.00.", "DONE: Cancel order #W1 and refund $100.50."]
    assert wrong_numbers(reply, evidence, done) == wrong


def test_a_stop_gets_a_second_opinion():
    from langchain_core.decisions import ClassifierResponse, NoulAnswer

    from support_platform.ai.checks import Checks, SupportRules

    class Says(SupportRules):
        yes: float = 0
        broken: bool = False
        asked: list = []

        def _classify(self, state, questions):
            self.asked.append(list(questions))
            if self.broken:
                raise RuntimeError("down")
            return ClassifierResponse(model="t", answers={q: NoulAnswer(type="noul", noul=self.yes) for q in questions})

    def risky(first, second, **kw):
        strong = Says(yes=second, asked=[], **kw)
        checks = Checks(Says(yes=first, asked=[]), second=strong)
        return checks.action_risk("Cancel order #W1", "cancel it"), len(strong.asked)

    assert risky(0.9, 0.1) == (False, 1)                 # the stronger model says it is fine
    assert risky(0.9, 0.9) == (True, 1)
    assert risky(0.1, 0.9) == (False, 0)                 # never asked about a "fine"
    assert risky(0.9, 0.1, broken=True) == (True, 1)     # no second opinion: the stop stays


def test_a_model_that_thinks_gets_no_temperature(monkeypatch):
    import support_platform.ai.models as models
    from support_platform.core.config import Settings
    monkeypatch.setattr(models, "init_chat_model", lambda name, **kw: kw)
    assert "temperature" not in models.make_model("openai:x", Settings(model_effort="low"))
    assert models.make_model("openai:x", Settings(model_effort="none"))["temperature"] == 0
    assert models.make_model("openai:x", Settings())["temperature"] == 0


def test_groq_waits_when_asked_and_answers_in_a_strict_form(monkeypatch):
    import support_platform.ai.models as models
    from support_platform.ai.checks import build_checks
    from support_platform.core.config import Settings
    monkeypatch.setattr(models, "init_chat_model", lambda name, **kw: kw)
    cfg = Settings(model="groq:x", decision_model="groq:x", model_effort="medium")
    made = models.make_model("groq:x", cfg)
    assert made["max_retries"] == 6 and made["temperature"] == 0 and made["reasoning_effort"] == "medium"
    assert build_checks(cfg).models[0].form == {"method": "json_schema", "strict": True}

