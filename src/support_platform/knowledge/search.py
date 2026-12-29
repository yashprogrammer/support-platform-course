"""The help centre: search with re-ranking.

Each article is split into its sections. A search compares the question with all
of them, takes the closest 50, and a second model puts the best 5 in order.

Notes for staff are left out when the articles are loaded, so an internal note
can never be quoted to a customer.
"""
from __future__ import annotations

import hashlib
import math
import pathlib
import re
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from functools import cached_property, lru_cache
from typing import Protocol

import numpy as np

from ..core.config import SHOP, Settings


@dataclass(frozen=True)
class Hit:
    doc: str
    title: str
    text: str
    score: float
    strong: bool                 # above the re-ranker's "this is relevant" line

    def cite(self) -> str:
        return f"[{self.title}]\n{self.text}"


class Models(Protocol):
    """An embedder and a re-ranker that belong together."""
    strong_at: float             # re-rank score that counts as relevant
    same_question_at: float      # similarity that counts as the same question
    def embed(self, texts: list[str]) -> np.ndarray: ...
    def rerank(self, query: str, texts: list[str]) -> list[float]: ...


def tokens(text: str) -> list[str]:
    words = re.findall(r"[a-z0-9]+", text.lower())
    skip = {"the", "a", "an", "is", "are", "do", "does", "i", "my", "you", "your", "to", "of", "for", "and",
            "or", "in", "on", "it", "can", "what", "how", "if", "be", "we", "with", "this", "that", "s", "me"}
    return [re.sub(r"(ing|ed|es|s)$", "", w) if len(w) > 4 else w for w in words if w not in skip]


class HashModels:
    """No AI, no download: counts words. Used by CI and as a baseline that a
    real embedding model must beat."""
    strong_at, same_question_at = 0.18, 0.92

    def embed(self, texts):
        out = np.zeros((len(texts), 1024), dtype=np.float32)
        for row, text in zip(out, texts, strict=True):
            for t, n in Counter(tokens(text)).items():
                row[int(hashlib.md5(t.encode()).hexdigest(), 16) % 1024] += 1 + math.log(n)
        return out / np.maximum(np.linalg.norm(out, axis=1, keepdims=True), 1e-9)

    def rerank(self, query, texts):
        docs = [Counter(tokens(t)) for t in texts]
        rare = {q: math.log(1 + len(docs) / (1 + sum(q in d for d in docs))) for q in set(tokens(query))}
        total = sum(rare.values()) or 1
        return [sum(w * d[q] / (d[q] + 1.2) for q, w in rare.items()) / total for d in docs]


class FastEmbedModels:
    """Small open models on the CPU (BGE small + MiniLM cross-encoder)."""
    strong_at, same_question_at = -8.0, 0.93

    def __init__(self, cache_dir: str):
        from fastembed import TextEmbedding
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        self.embedder = TextEmbedding("BAAI/bge-small-en-v1.5", cache_dir=cache_dir)
        self.ranker = TextCrossEncoder("Xenova/ms-marco-MiniLM-L-6-v2", cache_dir=cache_dir)

    def embed(self, texts):
        return np.array(list(self.embedder.embed(texts)), dtype=np.float32)

    def rerank(self, query, texts):
        return list(self.ranker.rerank(query, texts))


@lru_cache
def load_models(name: str, cache_dir: str) -> Models:
    return FastEmbedModels(cache_dir) if name == "fastembed" else HashModels()


def split(doc: str, text: str) -> list[dict]:
    """One chunk per "## " section, each carrying the article's title."""
    audience = "staff" if "audience: staff" in text else "customer"
    text = re.sub(r"<!--.*?-->", "", text, flags=re.S).strip()
    title, _, rest = text.removeprefix("# ").partition("\n")
    intro, *sections = re.split(r"^## ", rest, flags=re.M)
    if not sections:
        return [{"doc": doc, "title": title, "text": intro.strip(), "audience": audience}]
    chunks = []
    for section in sections:
        head, _, body = section.partition("\n")
        chunks.append({"doc": doc, "title": f"{title}: {head.strip()}",
                       "text": body.strip(), "audience": audience})
    return chunks


class Search:
    """All articles for customers, compared in memory. Fine for a few hundred of them."""

    def __init__(self, models: Callable[[], Models], folder: pathlib.Path = SHOP / "docs"):
        self._load = models
        parts = [c for p in sorted(folder.glob("*.md")) for c in split(p.stem, p.read_text())]
        self.parts = [c for c in parts if c["audience"] == "customer"]

    @cached_property
    def models(self) -> Models:
        """Loaded at the first search."""
        return self._load()

    @cached_property
    def vectors(self) -> np.ndarray:
        return self.models.embed([f"{c['title']}\n{c['text']}" for c in self.parts])

    def find(self, query: str, *, first: int = 50, best: int = 5, rerank: bool = True) -> list[Hit]:
        closeness = self.vectors @ self.models.embed([query])[0]
        picked = [(self.parts[i], float(closeness[i])) for i in np.argsort(-closeness)[:first]]
        if rerank:
            scores = self.models.rerank(query, [f"{c['title']}\n{c['text']}" for c, _ in picked])
            picked = sorted(((c, s) for (c, _), s in zip(picked, scores, strict=True)), key=lambda x: -x[1])
        return [Hit(c["doc"], c["title"], c["text"], float(s), not rerank or s >= self.models.strong_at)
                for c, s in picked[:best]]


def build_search(cfg: Settings) -> Search:
    return Search(lambda: load_models(cfg.search_models, cfg.search_cache_dir))