"""The metrics, in one place.

Both are free and exact: no AI judge, so they need no key and never change
their mind. Add judged metrics (such as answer quality) here once a judge
model is set up.
"""
from deepeval.metrics import BaseMetric, ToolCorrectnessMetric
from deepeval.models import DeepEvalBaseLLM
from deepeval.test_case import ToolCallParams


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
