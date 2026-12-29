"""B. Scores for single parts. The limits are the scores of today's offline
versions, so a change that makes a part worse fails here."""
import importlib.util

import pytest

from support_platform.evals.parts import make_search, search_scores


def test_search_without_ai_models():
    s = search_scores(make_search("hash"))
    print(s)
    assert s.top5 >= 0.94 and s.first >= 0.70


@pytest.mark.skipif(not importlib.util.find_spec("fastembed"), reason="uv sync --extra local-search")
def test_local_ai_models_beat_the_baseline():
    s = search_scores(make_search("fastembed"))
    print(s)
    assert s.top5 >= 0.97 and s.first >= 0.88

