"""Where the platform keeps its data."""
from __future__ import annotations

from dataclasses import dataclass

from ..core.config import Settings
from ..core.ports import Table


@dataclass
class Storage:
    table: Table
    checkpointer: object          # LangGraph's saved steps


def open_storage(cfg: Settings) -> Storage:
    from .sqlite import open_sqlite
    return open_sqlite(cfg)
