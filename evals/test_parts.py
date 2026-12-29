"""B. Scores for single parts. The limits are the scores of today's offline
versions, so a change that makes a part worse fails here."""
import importlib.util
import os

import pytest

from support_platform.ai.checks import build_checks
from support_platform.core.config import Settings
from support_platform.evals.parts import check_scores, make_search, search_scores

CHECKS = build_checks(Settings.from_env() if os.getenv("DECISION_MODEL") else Settings())


def test_search_without_ai_models():
    s = search_scores(make_search("hash"), CHECKS)
    print(s)
    assert s.top5 >= 0.94 and s.first >= 0.70 and s.refused >= 0.85


@pytest.mark.skipif(not importlib.util.find_spec("fastembed"), reason="uv sync --extra local-search")
def test_local_ai_models_beat_the_baseline():
    s = search_scores(make_search("fastembed"), CHECKS)
    print(s)
    assert s.top5 >= 0.97 and s.first >= 0.88 and s.refused == 1.0


@pytest.mark.parametrize("check,minimum", [("intake", 0.85), ("untrusted", 0.90), ("memory", 0.95)])
def test_decision_checks(check, minimum):
    score, wrong = check_scores(CHECKS)[check]
    print(check, score, wrong)
    assert score >= minimum
