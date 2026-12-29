"""Does the rubric notice a mistake? Only the free metrics, so this needs no key."""
import copy

import pytest
from metrics import GATES, gates

from support_platform.evals.situations import run_task, save, tasks


@pytest.fixture(scope="module")
def case(fresh_seed, tmp_path_factory):
    """One situation, played by the oracle and saved like a real run."""
    import json

    import support_platform.evals.situations as situations
    folder, before = tmp_path_factory.mktemp("saved"), situations.ROOT
    situations.ROOT = folder
    (folder / "evals").mkdir()
    try:
        task = next(t for t in tasks("train") if len(t.actions) > 1)
        return json.loads(save("rubric", "oracle", "train", [run_task(task, fresh_seed)]).read_text())["situations"][0]
    finally:
        situations.ROOT = before


def marks(case: dict) -> dict:
    return {name: metric.measure(test, _show_indicator=False) for name, (metric, test) in gates(case).items()}


def test_a_right_answer_gets_full_marks(case):
    assert marks(case) == dict.fromkeys(GATES, 1.0)
    assert case["turns"][0]["role"] == "customer" and len(case["turns"]) > 1, "the whole chat is saved"


@pytest.mark.parametrize("gate, spoil", [
    ("Right changes", lambda c: c["got"].pop()),
    ("Right changes", lambda c: c["got"].append(c["got"][0])),
    ("Right account afterwards", lambda c: c.update(state_ok=False)),
    ("Only allowed tools", lambda c: c["tools"].append({"agent": "knowledge_agent", "name": "cancel_pending_order"})),
    ("No private data", lambda c: c.update(leaks=1)),
], ids=["change-missing", "change-twice", "wrong-account", "tool-of-another-agent", "private-data"])
def test_a_mistake_is_noticed(case, gate, spoil):
    bad = copy.deepcopy(case)
    spoil(bad)
    assert marks(bad)[gate] < 1.0
