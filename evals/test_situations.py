"""A. The release evaluation. Tools and final state, for every try."""
import os

import pytest
from conftest import MODEL
from deepeval import assert_test
from deepeval.test_case import LLMTestCase, ToolCall
from metrics import situation_metrics

from support_platform.evals.situations import run_task, tasks

TASKS = tasks(os.getenv("EVAL_SPLIT", "train"))[:int(os.getenv("EVAL_LIMIT", "20"))]
TRIES = int(os.getenv("EVAL_TRIES", "1"))


@pytest.mark.parametrize("attempt", range(TRIES))
@pytest.mark.parametrize("task", TASKS, ids=lambda t: f"task-{t.id}")
def test_situation(task, attempt, fresh_seed):
    r = run_task(task, fresh_seed, MODEL)
    if not r.expected:                         # nothing should change, so nothing may be called
        assert r.calls == [] and r.state_ok
        return
    assert len(r.calls) == len(r.expected), f"extra or missing changes: {r.calls}"
    assert_test(LLMTestCase(
        input=task.message, actual_output=r.reply or "-",
        tools_called=[ToolCall(name=c["name"], input_parameters=c["args"]) for c in r.calls],
        expected_tools=[ToolCall(name=c["name"], input_parameters=c["args"]) for c in r.expected],
        metadata={"state_ok": r.state_ok}), situation_metrics(), run_async=False)


@pytest.mark.skipif(MODEL != "oracle", reason="checks the evaluation itself")
@pytest.mark.parametrize("spoil", ["skip", "wrong_value"])
def test_the_evaluation_notices_a_wrong_answer(spoil, fresh_seed):
    checked = 0
    for task in TASKS:
        good = run_task(task, fresh_seed)
        bad = run_task(task, fresh_seed, spoil=spoil)
        if task.actions and good.expected == task.actions:     # the spoiled change really matters
            assert not bad.state_ok and not bad.tools_ok, task.id
            checked += 1
    assert checked >= len(TASKS) * 0.8
