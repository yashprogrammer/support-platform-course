"""Settings for the eval runs.

    EVAL_MODEL   oracle (default, checks the platform) or a real model such as
                 openai:<name>, anthropic:<name>
    EVAL_LIMIT   how many evaluation situations (default 20)
"""
import os
import pathlib
import sys

HERE = pathlib.Path(__file__).parent
sys.path.insert(0, str(HERE))
MODEL = os.getenv("EVAL_MODEL", "oracle")

