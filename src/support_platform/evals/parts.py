"""Scores for single parts, so a bad result points at its cause.

    uv run python -m support_platform.evals.parts search            # no AI models
    uv run python -m support_platform.evals.parts search fastembed  # local AI models
"""
from __future__ import annotations

import json
import sys
import tempfile
from dataclasses import dataclass

from ..adapters import open_storage
from ..core.config import ROOT, Settings
from ..knowledge.search import Search, build_search

QUESTIONS = ROOT / "evals"


@dataclass
class SearchScore:
    first: float            # the right article is number 1
    top5: float             # the right article is in the best 5
    mrr: float              # 1 for first place, 1/2 for second, …

    def __str__(self) -> str:
        return f"first {self.first:.0%}  top5 {self.top5:.0%}  mrr {self.mrr:.2f}"


def search_scores(search: Search, rerank: bool = True, tenant: str = "urban-nest") -> SearchScore:
    asked = json.loads((QUESTIONS / "questions_search.json").read_text())
    ranks = []
    for question, doc in asked:
        if doc is None:                      # no article answers this one: 09 Decision checks
            continue
        hits = search.find(tenant, question, rerank=rerank)
        ranks.append(next((i for i, h in enumerate(hits, 1) if h.doc == doc), 0))
    return SearchScore(sum(r == 1 for r in ranks) / len(ranks), sum(r > 0 for r in ranks) / len(ranks),
                       sum(1 / r for r in ranks if r) / len(ranks))


def make_search(name: str) -> Search:
    folder = tempfile.mkdtemp()
    cfg = Settings(sqlite_path=f"{folder}/s.sqlite", search_models=name)
    search = build_search(cfg, open_storage(cfg).table)
    for tenant in ("urban-nest", "everyday-store"):
        search.publish_folder(tenant)
    return search


def main() -> None:
    search = make_search(sys.argv[2] if len(sys.argv) > 2 else "hash")
    for rerank in (False, True):
        print(f"re-ranking {'on ' if rerank else 'off'}  {search_scores(search, rerank)}")


if __name__ == "__main__":
    main()
