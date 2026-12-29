"""The help centre: versioned documents, search with re-ranking, FAQ cache.

  add       save one document's parts and vectors. Nobody finds them yet
  go_live   switch the shop to a new list of documents in one write
  find      closest 50 parts in this shop's live documents → re-rank → best 5
  cache     an answered FAQ is reused for a question with the same meaning,
            only in the same shop and while the same documents are live

Every key starts with the shop, and each hit's audience is checked again
before it is used, so an internal note can never be quoted to a customer.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from typing import Protocol

import numpy as np

from ..core import keys
from ..core.clock import now, stamp
from ..core.config import Settings
from ..core.ports import Delete, Put, Table
from ..core.tenants import TENANTS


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


class Index(Protocol):
    """Where the parts of each document and their vectors live."""
    def save(self, tenant: str, doc: str, chunks: list[dict], vectors: np.ndarray) -> None: ...
    def read(self, tenant: str, doc: str, count: int) -> list[dict]: ...
    def remove(self, tenant: str, doc: str, count: int) -> None: ...
    def nearest(self, tenant: str, docs: list[str], vector: np.ndarray, audience: str, k: int) -> list[dict]: ...


class TableIndex:
    """In our own table, compared in memory. Fine for a few hundred articles."""

    def __init__(self, table: Table):
        self.table = table
        self._loaded: dict[tuple[str, str], tuple[list[dict], np.ndarray]] = {}

    def save(self, tenant, doc, chunks, vectors):
        items = [{"pk": keys.docs(tenant, doc), "sk": f"CHUNK#{i:04d}", **c,
                  "vector": [round(float(x), 6) for x in vec]}
                 for i, (c, vec) in enumerate(zip(chunks, vectors, strict=True))]
        for i in range(0, len(items), 25):
            self.table.write(*(Put(x, force=True) for x in items[i:i + 25]))
        if len(self.table.query(keys.docs(tenant, doc), "CHUNK#")) != len(chunks):
            raise RuntimeError("The document is incomplete, so it can't go live")

    def read(self, tenant, doc, count):
        return self.table.query(keys.docs(tenant, doc), "CHUNK#")

    def remove(self, tenant, doc, count):
        rows = [Delete(c["pk"], c["sk"]) for c in self.read(tenant, doc, count)]
        for i in range(0, len(rows), 25):
            self.table.write(*rows[i:i + 25])

    def nearest(self, tenant, docs, vector, audience, k):
        self._loaded = {key: v for key, v in self._loaded.items() if key[0] != tenant or key[1] in docs}
        for doc in docs:
            if (tenant, doc) not in self._loaded:
                found = self.read(tenant, doc, 0)
                self._loaded[tenant, doc] = found, np.array([c["vector"] for c in found], dtype=np.float32)
        have = [self._loaded[tenant, d] for d in docs if self._loaded[tenant, d][0]]
        if not have:
            return []
        chunks, vectors = [c for part, _ in have for c in part], np.vstack([v for _, v in have])
        closeness = vectors @ vector
        order = [i for i in np.argsort(-closeness) if chunks[i]["audience"] == audience][:k]
        return [{**chunks[i], "closeness": float(closeness[i])} for i in order]


class Search:
    def __init__(self, table: Table, models: Models, index: Index | None = None):
        self.table, self._models, self.index = table, models, index or TableIndex(table)

    @property
    def models(self) -> Models:
        """Loaded at the first search: most requests never need them."""
        if callable(self._models):
            self._models = self._models()
        return self._models

    # ------------------------------------------------------------ documents
    def add(self, tenant: str, doc: str, chunks: list[dict]) -> None:
        """Save one document. Nobody finds it until it is on the live list."""
        vectors = self.models.embed([f"{c['title']}\n{c['text']}" for c in chunks])
        self.index.save(tenant, doc, chunks, vectors)
        rows = [Put({"pk": keys.places(tenant), "sk": f"{c['title']}|{doc}", "doc": doc, "place": c.get("place", ""),
                     "picture": c.get("picture", "")}, force=True) for c in chunks if c.get("place") or c.get("picture")]
        for i in range(0, len(rows), 25):
            self.table.write(*rows[i:i + 25])

    def remove(self, tenant: str, doc: str, count: int) -> None:
        rows = [Delete(keys.places(tenant), f"{c['title']}|{doc}") for c in self.index.read(tenant, doc, count)]
        for i in range(0, len(rows), 25):
            self.table.write(*rows[i:i + 25])
        self.index.remove(tenant, doc, count)

    def place(self, tenant: str, title: str) -> dict:
        """The page and picture behind a source, for documents that have them."""
        rows = self.table.query(keys.places(tenant), f"{title}|")
        live = self.live(tenant) if rows else []
        return next(({k: r[k] for k in ("place", "picture") if r[k]} for r in rows if r["doc"] in live), {})

    # ------------------------------------------------------------ the live list
    def live(self, tenant: str) -> list[str]:
        item = self.table.get(keys.shop(tenant), "DOCS") or {}
        return item["docs"] if "docs" in item else [item["version"]] if item else []

    def go_live(self, tenant: str, docs: list[str], what: str) -> str:
        """Switch to this list in one write. Two people at once: the second gets a Conflict."""
        before = self.table.get(keys.shop(tenant), "DOCS") or {"pk": keys.shop(tenant), "sk": "DOCS"}
        version = "v" + keys.digest(tenant, sorted(docs))
        self.table.write(Put({**before, "docs": docs, "version": version, "at": now()}),
                         Put({"pk": keys.shop(tenant), "sk": f"RELEASE#{stamp()}", "docs": docs, "what": what, "at": now()}, force=True))
        return version

    def releases(self, tenant: str) -> list[dict]:
        """The last two live lists, newest first."""
        return self.table.query(keys.shop(tenant), "RELEASE#", limit=2, newest_first=True)

    def id_of(self, name: str, text: str) -> str:
        return f"{name}-{keys.digest(type(self.models).__name__, type(self.index).__name__, text)[:8]}"

    def publish(self, tenant: str, docs: dict[str, str]) -> str:
        """Make these articles, and only these, the live ones."""
        if not docs:
            raise ValueError("No documents to publish")
        for name, text in docs.items():
            self.add(tenant, self.id_of(name, text), split(name, text))
        return self.go_live(tenant, [self.id_of(n, t) for n, t in sorted(docs.items())], "loaded the shop's articles")

    @staticmethod
    def folder(tenant: str) -> dict[str, str]:
        return {p.stem: p.read_text() for p in (TENANTS[tenant].folder / "docs").glob("*.md")}

    def publish_folder(self, tenant: str) -> str:
        return self.publish(tenant, self.folder(tenant))

    def version(self, tenant: str) -> str:
        """Changes with every change of the live list. The FAQ cache hangs on it."""
        return (self.table.get(keys.shop(tenant), "DOCS") or {}).get("version", "")

    # ------------------------------------------------------------ searching
    def find(self, tenant: str, query: str, *, audience: str = "customer", first: int = 50,
             best: int = 5, rerank: bool = True) -> list[Hit]:
        picked = self.index.nearest(tenant, self.live(tenant), self.models.embed([query])[0], audience, first)
        if not picked:
            return []
        if rerank:
            scores = self.models.rerank(query, [f"{c['title']}\n{c['text']}" for c in picked])
            ranked = sorted(zip(picked, scores, strict=True), key=lambda x: -x[1])[:best]
        else:
            ranked = [(c, c["closeness"]) for c in picked][:best]
        return [Hit(c["doc"], c["title"], c["text"], float(s), not rerank or s >= self.models.strong_at)
                for c, s in ranked if c["audience"] == audience]          # checked again before use

    # ------------------------------------------------------------ FAQ cache
    def cached(self, tenant: str, question: str) -> dict | None:
        entries = [e for e in self.table.query(keys.cache(tenant, self.version(tenant)), "Q#")
                   if e["expires"] > now()]
        if not entries:
            return None
        close = np.array([e["vector"] for e in entries]) @ self.models.embed([question])[0]
        i = int(np.argmax(close))
        return entries[i] if close[i] >= self.models.same_question_at else None

    def remember(self, tenant: str, question: str, answer: str, found: list[dict], hours: float = 24) -> None:
        """Only called for general questions whose answer passed its check."""
        self.table.write(Put({
            "pk": keys.cache(tenant, self.version(tenant)), "sk": f"Q#{keys.digest(question.lower())}",
            "question": question, "answer": answer, "found": found, "expires": now() + hours * 3600, "at": stamp(),
            "vector": [round(float(x), 6) for x in self.models.embed([question])[0]]}, force=True))


def build_search(cfg: Settings, table: Table) -> Search:
    index = None
    if cfg.vectors_bucket:
        from ..adapters.aws import S3VectorIndex
        index = S3VectorIndex(cfg.vectors_bucket, cfg.aws_region)
    return Search(table, lambda: load_models(cfg.search_models, cfg.search_cache_dir), index)
