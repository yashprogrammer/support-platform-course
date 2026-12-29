"""What the platform needs from a database and a queue. Nothing more.

The business code only knows these interfaces. SQLite implements them on a
laptop, DynamoDB and SQS implement them on AWS, and the same test suite runs
against both (tests/test_adapters.py).

Rules every Table follows:
  * An item is a dict with `pk` and `sk`. Optional `gpk`/`gsk` put it in the
    one secondary index, used for "what is due by now?" questions.
  * `write()` saves all its operations or none.
  * Every `Put` checks the version it read (`v`). If someone else changed the
    item in between, the write fails with `Conflict` and the caller re-reads.
"""
from __future__ import annotations

from dataclasses import dataclass, field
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


@dataclass
class Check:
    """Write nothing, but fail the whole transaction unless this is true."""
    pk: str
    sk: str
    equals: dict = field(default_factory=dict)


class Table(Protocol):
    def get(self, pk: str, sk: str) -> dict | None: ...
    def query(self, pk: str, prefix: str = "", limit: int = 1000,
              newest_first: bool = False) -> list[dict]: ...
    def due(self, gpk: str, upto: str, limit: int = 100) -> list[dict]: ...
    def write(self, *ops: Put | Delete | Check) -> None: ...
    def increment(self, pk: str, sk: str, field: str, by: int,
                  ceiling: int | None = None) -> bool: ...


@dataclass
class Message:
    queue: str
    body: dict
    receipt: str
    receives: int = 1


class Files(Protocol):
    """Uploaded documents and their pictures. A key starts with the shop."""
    def put(self, key: str, data: bytes, mime: str) -> None: ...
    def get(self, key: str) -> bytes: ...
    def has(self, key: str) -> bool: ...
    def delete(self, prefix: str) -> None: ...
    def link(self, key: str, download_as: str = "") -> str:
        """An address the browser can open for a few minutes."""
    def upload_form(self, key: str, max_bytes: int) -> dict:
        """Where the browser may send exactly this file: {url, fields}."""


class Queue(Protocol):
    """At-least-once delivery. A message that is not acknowledged comes back;
    after `max_receives` tries it moves to the dead-letter queue."""
    def send(self, queue: str, body: dict, delay: float = 0) -> None: ...
    def receive(self, queue: str) -> Message | None: ...
    def ack(self, message: Message) -> None: ...
    def depth(self, queue: str) -> int: ...
    def dead(self, queue: str) -> list[dict]: ...
