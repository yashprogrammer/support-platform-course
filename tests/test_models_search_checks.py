"""The model gateway, the search, the cache and the decision checks."""
import threading

import pytest
from langchain_core.messages import AIMessage, HumanMessage

from support_platform.ai.checks import CAREFUL, Checks, SupportRules
from support_platform.ai.models import BudgetSpent, NoModel, Route, Scope, scope
from support_platform.core import clock
from support_platform.core.config import Settings
from support_platform.core.redact import redact
from support_platform.knowledge.search import split


class Broken(SupportRules):
    def _classify(self, state, questions):
        raise ConnectionError("down")


# ---------------------------------------------------------------- model gateway
def used_models(shop, run):
    return [m["model"] for m in shop.table.query(f"T#{run['tenant']}#R#{run['id']}", "MODEL#")]


def test_fallback_keeps_the_chat_working(make_shop):
    shop = make_shop(model="fake-down", model_fallback="fake", decision_model="rules")
    r = shop.ask(f"Where is order {shop.orders()[0]['order_id']}?")
    assert "delivered" in r["reply"] and set(used_models(shop, r)) == {"fake"}


def test_all_models_down_hands_over_to_a_person(make_shop):
    shop = make_shop(model="fake-down", decision_model="rules")
    r = shop.ask("Where are my orders?")
    assert (r["status"], r["outcome"]) == ("done", "person") and "a person will take over" in r["reply"]


def test_a_broken_model_is_skipped_for_a_while(make_shop):
    asked = []

    def factory(name):
        class M:
            def bind_tools(self, tools=(), **k):
                return self

            def invoke(self, messages, **k):
                asked.append(name)
                if name == "bad":
                    raise TimeoutError
                return AIMessage("hi")
        return M()
    shop = make_shop(model="bad", model_fallback="good", model_factory=factory, decision_model="rules")
    m = shop.p.models.model("supervisor")
    for _ in range(5):
        assert m.invoke([HumanMessage("x")]).content == "hi"
    assert asked.count("bad") == 3 and asked.count("good") == 5


def test_ab_split_is_fair_and_sticky():
    route = Route(["a"], challenger="b", percent=20)
    sides = [route.pick(f"conv_{i}")[0] for i in range(5000)]
    assert 0.17 < sides.count("b") / 5000 < 0.23
    assert all(route.pick(f"conv_{i}")[0] == s for i, s in enumerate(sides))
    assert route.pick(next(f"conv_{i}" for i, s in enumerate(sides) if s == "b")) == ["b", "a"]


def test_50_parallel_calls_cannot_overspend(make_shop):
    shop = make_shop(daily_token_budget=20_000)
    model, results = shop.p.models.model("specialist"), []

    def call():
        scope.set(Scope("urban-nest", "c"))
        try:
            model.invoke([HumanMessage("ARTICLES: " + "word " * 2000)])
            results.append("ok")
        except BudgetSpent:
            results.append("stopped")
    ts = [threading.Thread(target=call) for _ in range(50)]
    [t.start() for t in ts]
    [t.join() for t in ts]
    assert shop.p.models.spent("urban-nest") <= 20_000
    assert set(results) == {"ok", "stopped"} and len(results) == 50
    assert shop.p.models.spent("everyday-store") == 0            # one shop cannot use another's budget


def test_a_failed_call_gives_its_tokens_back(make_shop):
    shop = make_shop(model="fake-down")
    scope.set(Scope("urban-nest", "c"))
    with pytest.raises(NoModel):
        shop.p.models.model("specialist").invoke([HumanMessage("x")])
    assert shop.p.models.spent("urban-nest") == 0


def test_gateway_models_use_the_configured_address():
    from support_platform.ai.models import make_model
    m = make_model("gateway:claude-haiku-5-5", Settings(model_gateway_url="http://gateway.local/v1"))
    assert m.model_name == "claude-haiku-5-5" and "gateway.local" in str(m.openai_api_base)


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


def test_a_new_version_goes_live_in_one_step_and_retires_the_cache(shop):
    q = "What is your return policy?"
    assert "30 days" in shop.ask(q)["reply"] and shop.p.search.cached("urban-nest", q)
    docs = {"returns": "# Returns\n## Return window\nAsk for the return within 45 days of delivery. Policy for returns."}
    old = shop.p.search.version("urban-nest")
    assert shop.p.search.publish("urban-nest", docs) != old
    assert shop.p.search.cached("urban-nest", q) is None
    assert "45 days" in shop.ask(q)["reply"]


def test_cache_never_crosses_shops_and_expires(shop):
    q = "What is your return policy?"
    shop.ask(q)
    assert shop.p.search.cached("urban-nest", q) and shop.p.search.cached("everyday-store", q) is None
    clock.travel(25 * 3600)
    assert shop.p.search.cached("urban-nest", q) is None


def test_personal_questions_are_never_cached(shop):
    shop.ask(f"Where is order {shop.orders()[0]['order_id']}?")
    shop.ask("Where are my orders?")
    assert shop.table.query(f"T#urban-nest#FAQ#{shop.p.search.version('urban-nest')}") == []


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


def test_personal_data_never_reaches_the_decision_model():
    seen = []

    class Spy(SupportRules):
        def _classify(self, state, questions):
            seen.append(str(state))
            return super()._classify(state, questions)
    Checks(Spy()).intake("I am at jo@example.com, 415-555-0123, 12 Oak Street, card 4242 4242 4242 4242, order #W1234567")
    assert not any(x in seen[0] for x in ("jo@", "0123", "Oak", "4242")) and "#W1234567" in seen[0]


def test_redaction_leaves_order_numbers_and_prices():
    text = "Order #W1234567 cost $1,234.50 and arrived 12 days ago."
    assert redact(text) == text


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


def test_card_numbers_are_removed_before_any_model_sees_them(make_shop):
    seen = []

    class Spy:
        def bind_tools(self, tools=(), **k):
            return self

        def invoke(self, messages, **k):
            seen.append(" ".join(str(m.content) for m in messages))
            return AIMessage("Thanks!")
    make_shop(model_factory=lambda name: Spy()).ask("my card is 4242 4242 4242 4242")
    assert "4242" not in "".join(seen) and "[card removed]" in seen[0]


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


def test_the_backup_has_its_own_settings(monkeypatch):
    """The main model fails, the backup answers: with its own effort and its own wording."""
    import support_platform.ai.models as models
    from support_platform.ai.checks import CHAT_WORDING, Checks, SupportRules
    from support_platform.ai.decisions import ChatDecisionModel
    from support_platform.core.config import Settings
    monkeypatch.setattr(models, "init_chat_model", lambda name, **kw: kw)
    cfg = Settings(model="openai:a", model_effort="low", model_fallback="groq:b", backup_effort="medium")
    assert models.make_model("openai:a", cfg)["reasoning_effort"] == "low"
    assert models.make_model("groq:b", cfg)["reasoning_effort"] == "medium"

    class Down(SupportRules):
        def _classify(self, state, questions):
            raise RuntimeError("no credits")

    class Chat(ChatDecisionModel):
        seen: list = []

        def _classify(self, state, questions):
            self.seen.append(questions["action_risk"])
            return SupportRules()._classify(state, questions)

    backup = Chat(model="b", seen=[])
    assert Checks(Down(), backup).action_risk("Cancel order #W1", "cancel it") is False
    assert backup.seen == [CHAT_WORDING["action_risk"]]


def test_special_spaces_do_not_slip_past_our_checks(make_shop):
    """Groq writes "90 days" with a narrow space. The number check looks for a normal one."""
    from support_platform.ai.checks import wrong_numbers
    said = "Return it within 90\u202fdays to your [credit card\u202f1]."

    class Fancy:
        def invoke(self, messages, **kw):
            return AIMessage(said, tool_calls=[
                {"name": "t", "args": {"to": ["[credit card\u00a01]"], "n": 1}, "id": "1"}])

    gateway = make_shop(model_factory=lambda name: Fancy()).p.models
    token = scope.set(Scope("urban-nest", "c1"))
    try:
        reply = gateway.call("specialist", [], {})
    finally:
        scope.reset(token)
    assert reply.content == "Return it within 90 days to your [credit card 1]."
    assert reply.tool_calls[0]["args"] == {"to": ["[credit card 1]"], "n": 1}
    evidence = "Returns are possible for 30 days."
    assert wrong_numbers(said, evidence, []) == set()               # what slipped through before
    assert wrong_numbers(reply.content, evidence, []) == {"90"}