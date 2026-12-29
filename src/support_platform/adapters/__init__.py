"""Where the platform keeps its data."""
from __future__ import annotations

from dataclasses import dataclass

from ..core.config import Settings
from ..core.ports import Files, Queue, Table

QUEUES = ("runs", "payments", "events", "documents")


@dataclass
class Storage:
    table: Table
    queue: Queue
    checkpointer: object          # LangGraph's saved steps
    files: Files


def open_files(cfg: Settings) -> Files:
    from .sqlite import LocalFiles
    return LocalFiles(cfg.sqlite_path + "-files")


def open_storage(cfg: Settings) -> Storage:
    from .sqlite import open_sqlite
    return open_sqlite(cfg)
