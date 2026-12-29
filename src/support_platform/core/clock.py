"""One clock for the whole platform, so tests can move time."""
from __future__ import annotations

import time

DAY = 86_400
_offset = 0.0


def now() -> float:
    return time.time() + _offset


def travel(seconds: float) -> None:
    """Tests only: jump forward."""
    global _offset
    _offset += seconds


def reset() -> None:
    global _offset
    _offset = 0.0


def stamp(ts: float | None = None) -> str:
    """A time as text that sorts correctly (used in database keys)."""
    return f"{now() if ts is None else ts:017.6f}"
