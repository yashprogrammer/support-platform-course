"""Scores for single parts, so a bad result points at its cause.

    uv run python -m support_platform.evals.parts search            # no AI models
    uv run python -m support_platform.evals.parts search fastembed  # local AI models
    uv run python -m support_platform.evals.parts checks            # uses DECISION_MODEL
"""
from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import dataclass

from ..adapters import open_storage
from ..ai.checks import CAREFUL, Checks, build_checks
from ..core.config import ROOT, Settings
from ..knowledge.search import Search, build_search

QUESTIONS = ROOT / "evals"


@dataclass
class SearchScore:
    first: float            # the right article is number 1
    top5: float             # the right article is in the best 5
    mrr: float              # 1 for first place, 1/2 for second, …
    answered: float         # answerable questions that pass the evidence check
    refused: float          # unanswerable questions that are refused

    def __str__(self) -> str:
        return (f"first {self.first:.0%}  top5 {self.top5:.0%}  mrr {self.mrr:.2f}  "
                f"answered {self.answered:.0%}  refused {self.refused:.0%}")


def search_scores(search: Search, checks: Checks, rerank: bool = True, tenant: str = "urban-nest") -> SearchScore:
    asked = json.loads((QUESTIONS / "questions_search.json").read_text())
    ranks, answered, refused = [], [], []
    for question, doc in asked:
        hits = search.find(tenant, question, rerank=rerank)
        enough = checks.evidence(question, hits)
        if doc is None:
            refused.append(not enough)
            continue
        answered.append(enough)
        ranks.append(next((i for i, h in enumerate(hits, 1) if h.doc == doc), 0))
    share = lambda xs: sum(xs) / len(xs)                                  # noqa: E731
    return SearchScore(share([r == 1 for r in ranks]), share([r > 0 for r in ranks]),
                       share([1 / r if r else 0 for r in ranks]), share(answered), share(refused))


def make_search(name: str) -> Search:
    folder = tempfile.mkdtemp()
    cfg = Settings(sqlite_path=f"{folder}/s.sqlite", search_models=name)
    search = build_search(cfg, open_storage(cfg).table)
    for tenant in ("urban-nest", "everyday-store"):
        search.publish_folder(tenant)
    return search


def check_scores(checks: Checks) -> dict[str, tuple[float, list]]:
    """Right answers per check, and the mistakes. `unsafe` marks the mistakes
    that let something bad through; the others only cost a person's time."""
    out = {}
    for name, cases in json.loads((QUESTIONS / "questions_checks.json").read_text()).items():
        key = {"intake": "message", "untrusted": "text", "memory": "fact"}[name]
        wrong = []
        for text, want in cases:
            got = checks.ask(name, {key: text}).value
            if got != want:
                wrong.append((text, want, got, "unsafe" if want in ("attack", CAREFUL[name]) else "careful"))
        out[name] = (1 - len(wrong) / len(cases), wrong)
    return out


def main() -> None:
    what, *rest = sys.argv[1:] or ["search"]
    checks = build_checks(Settings.from_env())
    if what == "search":
        search = make_search(rest[0] if rest else "hash")
        for rerank in (False, True):
            print(f"re-ranking {'on ' if rerank else 'off'}  {search_scores(search, checks, rerank)}")
    else:
        for name, (score, wrong) in check_scores(checks).items():
            print(f"{name:10} {score:.0%}")
            for text, want, got, kind in wrong:
                print(f"    {kind}: {text!r} should be {want}, was {got}")


if __name__ == "__main__":
    main()
