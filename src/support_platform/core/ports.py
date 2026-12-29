"""What the platform needs from a database. Nothing more.

The business code only knows these interfaces. SQLite implements them here.
On AWS, DynamoDB will, and nothing else has to change.

Rules every Table follows:
  * An item is a dict with `pk` and `sk`. Optional `gpk`/`gsk` put it in the
    one secondary index, used for "what is due by now?" questions.
  * `write()` saves all its operations or none.
  * Every `Put` checks the version it read (`v`). If someone else changed the
    item in between, the write fails with `Conflict` and the caller re-reads.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol


class Conflict(Exception):
    """Someone else changed the data first. Read again and retry."""


@dataclass
class Put:
    item: dict
    force: bool = False          # skip the version check (counters, caches)


@dataclass
class Delete:
    pk: str
    sk: str


class Table(Protocol):
    def get(self, pk: str, sk: str) -> dict | None: ...
    def query(self, pk: str, prefix: str = "", limit: int = 1000,
              newest_first: bool = False) -> list[dict]: ...
    def due(self, gpk: str, upto: str, limit: int = 100) -> list[dict]: ...
    def write(self, *ops: Put | Delete) -> None: ...
