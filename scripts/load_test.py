"""How does the platform behave when many people write at the same moment?

    export AWS_PROFILE=support-platform
    uv run python scripts/load_test.py 20        # 20 people, one general question each

Each question gets a different wording, so the ready answers do not help.
It costs a few cents of OpenAI use.
"""
from __future__ import annotations

import statistics
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

from aws_check import BUSY, EVERYDAY, HANDED_OVER, URBAN, Person

TOPICS = ("How long does delivery take?", "What does shipping cost?", "How long is the warranty?", "Can I return shoes?", "How do gift cards work?")


def main(people: int) -> int:
    signed_in = [Person(n, s) for n in ("chen", "fatima", "isabella") for s in (URBAN, EVERYDAY)]

    def one(i: int) -> tuple[float, float, bool]:
        p = Person.__new__(Person)
        p.__dict__ = {**signed_in[i % len(signed_in)].__dict__, "chat": None}
        start = time.time()
        made = p.post("/v1/chat", message=f"{TOPICS[i % len(TOPICS)]} (question {uuid.uuid4().hex[:5]})", send_id=uuid.uuid4().hex)
        saved = time.time() - start
        if made.status_code != 202:
            return saved, saved, False
        run = p.wait(made.json()["run_id"], 280)
        return saved, time.time() - start, run["status"] == "done" and HANDED_OVER not in run["reply"]
    with ThreadPoolExecutor(people) as pool:
        got = list(pool.map(one, range(people)))
    saved, done = sorted(g[0] for g in got), sorted(g[1] for g in got)
    late = lambda xs: xs[min(len(xs) - 1, round(len(xs) * 0.95))]                  # noqa: E731
    print(f"{people} people at once: {sum(g[2] for g in got)} got an answer from the assistant")
    print(f"  message saved   half within {statistics.median(saved):5.1f} s, 95% within {late(saved):5.1f} s")
    print(f"  answer          half within {statistics.median(done):5.1f} s, 95% within {late(done):5.1f} s")
    print(f"  asked again because every machine was busy: {len(BUSY)} times")
    return 0 if all(g[2] for g in got) else 1


if __name__ == "__main__":
    raise SystemExit(main(int(sys.argv[1]) if len(sys.argv) > 1 else 20))
