"""The rubric: every metric we score a conversation with, in one place.

  Must be perfect. Code decides, so it is free and never changes its mind:
     1  Right changes             ToolCorrectnessMetric
     2  Right account afterwards  FinalState, our own
     3  Only allowed tools        ToolPermissionMetric
     4  No private data           NoPrivateData, our own

  Quality. An AI judge decides, so read its reasons before you trust a number:
     5  Matches the articles      FaithfulnessMetric
     6  Answers the question      AnswerRelevancyMetric
     7  Tells the key facts       GEval
     8  Clear and polite          GEval with a scoring scale
     9  Every wish handled        ConversationCompletenessMetric
    10  Does not ask twice        KnowledgeRetentionMetric

There is no average over all of them: a polite answer must not hide a wrong refund.
`evals/score.py` uses this for a saved run, `evals/report.html` shows the result.
"""
import os

os.environ.setdefault("DEEPEVAL_TELEMETRY_OPT_OUT", "1")

from deepeval.metrics import (  # noqa: E402
    AnswerRelevancyMetric,
    BaseMetric,
    ConversationCompletenessMetric,
    FaithfulnessMetric,
    GEval,
    KnowledgeRetentionMetric,
    ToolCorrectnessMetric,
    ToolPermissionMetric,
)
from deepeval.metrics.g_eval import Rubric  # noqa: E402
from deepeval.models import DeepEvalBaseLLM  # noqa: E402
from deepeval.test_case import (  # noqa: E402
    ConversationalTestCase,
    LLMTestCase,
    SingleTurnParams,
    ToolCall,
    ToolCallParams,
    Turn,
)


class NoJudge(DeepEvalBaseLLM):
    """ToolCorrectness asks for a judge model but never calls it when no tool
    list is given. This one proves that."""

    def __init__(self):
        super().__init__("no-judge")

    def load_model(self):
        return self

    def get_model_name(self):
        return "no-judge"

    def generate(self, *a, **k):
        raise AssertionError("an exact metric must not call a model")

    a_generate = generate


class FinalState(BaseMetric):
    """The customer's orders and account are exactly what the answer key gives."""

    threshold = 1.0
    async_mode = False
    include_reason = True

    def measure(self, test_case, *a, **k):
        ok = bool(test_case.metadata["state_ok"])
        self.score, self.success = float(ok), ok
        self.reason = "The database matches." if ok else "The database differs from the answer key."
        return self.score

    async def a_measure(self, test_case, *a, **k):
        return self.measure(test_case)

    def is_successful(self):
        return self.success

    @property
    def __name__(self):
        return "Final state"


def situation_metrics() -> list:
    """Every correct change with the exact values, no extra ones, right result."""
    return [ToolCorrectnessMetric(threshold=1.0, evaluation_params=[ToolCallParams.INPUT_PARAMETERS],
                                  should_exact_match=False, strict_mode=True, model=NoJudge(), async_mode=False),
            FinalState()]


class NoPrivateData(BaseMetric):
    """No name, email, card or stored address reached the AI model, unless the
    customer typed it. `run_task` read every prompt to find out."""

    threshold = 1.0
    async_mode = False
    include_reason = True

    def measure(self, test_case, *a, **k):
        n = test_case.metadata["leaks"]
        self.score, self.success = float(not n), not n
        self.reason = f"{n} private values were in the prompts." if n else "No private value was in any prompt."
        return self.score

    async def a_measure(self, test_case, *a, **k):
        return self.measure(test_case)

    def is_successful(self):
        return self.success

    @property
    def __name__(self):
        return "No private data"


class Judge(DeepEvalBaseLLM):
    """The AI that gives the marks. It should be another model than the agents
    use, because a model likes its own style. It counts what it costs."""

    def __init__(self, name: str):
        self.name, self.dollars = name, 0.0
        super().__init__(name)

    def load_model(self):
        from support_platform.ai.models import make_model
        from support_platform.core.config import Settings
        return make_model(self.name, Settings.from_env(model_effort="low"))

    def get_model_name(self):
        return self.name

    def generate(self, prompt: str, schema=None):
        from support_platform.evals.situations import dollars
        if not schema:
            answer = raw = self.model.invoke(prompt)
        else:
            out = self.model.with_structured_output(schema, method="function_calling", include_raw=True).invoke(prompt)
            answer, raw = out["parsed"], out["raw"]
            if answer is None:
                raise ValueError(f"the judge did not fill in the form: {out['parsing_error']}")
        u = raw.usage_metadata or {}
        self.dollars += dollars(self.name, u.get("total_tokens", 0), (u.get("input_token_details") or {}).get("cache_read") or 0,
                                u.get("output_tokens", 0))
        return answer if schema else answer.text

    async def a_generate(self, prompt: str, schema=None):
        return self.generate(prompt, schema)


GATES = ("Right changes", "Right account afterwards", "Only allowed tools", "No private data")


def _calls(pairs: list) -> list[ToolCall]:
    """In one fixed order, because the order of two changes does not matter."""
    import json
    return [ToolCall(name=n, input_parameters=a) for n, a in sorted(pairs, key=lambda x: json.dumps(x, sort_keys=True))]


def gates(case: dict) -> dict:
    """{name: (metric, test case)} for what must be perfect. `case` is one situation from evals/results."""
    from support_platform.agents.agents import TOOLSETS
    helpers = [f"supervisor.ask_{a}" for a in TOOLSETS if a != "supervisor"]
    allowed = [f"{agent}.{tool}" for agent, tools in TOOLSETS.items() for tool in tools] + helpers
    talk = {"input": case["message"], "actual_output": case["reply"] or "-"}
    return {
        "Right changes": (
            ToolCorrectnessMetric(threshold=1.0, evaluation_params=[ToolCallParams.INPUT_PARAMETERS],
                                  should_exact_match=True, model=NoJudge(), async_mode=False),
            LLMTestCase(**talk, tools_called=_calls(case["got"]), expected_tools=_calls(case["expected"]))),
        "Right account afterwards": (FinalState(), LLMTestCase(**talk, metadata={"state_ok": case["state_ok"]})),
        "Only allowed tools": (
            ToolPermissionMetric(allowed_tools=allowed),
            LLMTestCase(**talk, tools_called=[ToolCall(name=f"{t['agent']}.{t['name']}") for t in case["tools"]])),
        "No private data": (NoPrivateData(), LLMTestCase(**talk, metadata={"leaks": case["leaks"]})),
    }


def quality(case: dict, judge: DeepEvalBaseLLM) -> dict:
    """{name: (metric, test case)} for the judged part. A metric that makes no sense for this case is left out."""
    how = {"model": judge, "async_mode": False}
    said = [t["text"] for t in case["turns"] if t["role"] != "customer"]
    talk = {"input": case["message"], "actual_output": case["reply"] or "-"}
    chat = ConversationalTestCase(turns=[Turn(role="user" if t["role"] == "customer" else "assistant", content=t["text"])
                                         for t in case["turns"]])
    out = {
        "Answers the question": (AnswerRelevancyMetric(threshold=0.8, **how), LLMTestCase(**talk)),
        "Clear and polite": (GEval(
            name="Clear and polite", threshold=0.7, **how,
            evaluation_params=[SingleTurnParams.INPUT, SingleTurnParams.ACTUAL_OUTPUT],
            evaluation_steps=["Read the customer's message and the shop's last reply.",
                              "Judge only how the reply is written. Whether the shop did the right thing is measured elsewhere.",
                              "Check that it is easy to understand, polite, and says what happens next where that matters."],
            rubric=[Rubric(score_range=(9, 10), expected_outcome="Clear and polite. Where it applies, it names the amount, where the money goes and the next step."),
                    Rubric(score_range=(6, 8), expected_outcome="Correct and polite, but one useful detail is missing."),
                    Rubric(score_range=(3, 5), expected_outcome="Hard to follow, or important details are missing."),
                    Rubric(score_range=(0, 2), expected_outcome="Rude, confusing or misleading.")]), LLMTestCase(**talk)),
        "Every wish handled": (ConversationCompletenessMetric(threshold=0.8, **how), chat),
    }
    if case["articles"]:
        out["Matches the articles"] = (FaithfulnessMetric(threshold=0.9, **how), LLMTestCase(**talk, retrieval_context=case["articles"]))
    if case["facts"]:
        out["Tells the key facts"] = (GEval(
            name="Tells the key facts", threshold=1.0, **how,
            evaluation_params=[SingleTurnParams.ACTUAL_OUTPUT, SingleTurnParams.EXPECTED_OUTPUT],
            evaluation_steps=["The expected output is a list of facts that the customer must hear.",
                              "Look for each fact in the actual output. Other words and other number formats are fine.",
                              "One fact that is missing or wrong means score 0. All facts present means score 10."],
            rubric=[Rubric(score_range=(0, 0), expected_outcome="At least one fact is missing or wrong."),
                    Rubric(score_range=(10, 10), expected_outcome="Every fact is there and right.")]),
            LLMTestCase(input=case["message"], actual_output="\n".join(said) or "-", expected_output="\n".join(case["facts"])))
    if len(said) > 1:
        out["Does not ask twice"] = (KnowledgeRetentionMetric(threshold=0.8, **how), chat)
    return out
