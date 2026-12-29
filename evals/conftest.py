"""Settings for the eval runs.

    EVAL_MODEL   oracle (default, checks the platform) or a real model such as
                 openai:<name>, anthropic:<name>
    EVAL_LIMIT   how many evaluation situations (default 20)
"""
import os
import pathlib
import sys

import pytest

HERE = pathlib.Path(__file__).parent
sys.path[:0] = [str(HERE), str(HERE.parent / "tests")]
MODEL = os.getenv("EVAL_MODEL", "oracle")


@pytest.fixture(scope="session")
def fresh_seed(tmp_path_factory):
    from support_platform.evals.situations import fresh_shop
    return fresh_shop(tmp_path_factory.mktemp("seed"))
