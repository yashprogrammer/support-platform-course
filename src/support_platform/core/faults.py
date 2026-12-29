"""Crash on purpose, once, to prove recovery works.

    CRASH_AT=after_refund_saved uv run python -m support_platform.app.worker

The process dies the way a power cut would: no cleanup, no goodbye. A marker
file makes sure the restarted process does not crash again.
"""
from __future__ import annotations

import os
import pathlib

POINTS = ("after_first_tool", "before_refund_saved", "after_refund_saved",
          "after_provider_paid")


class Faults:
    def __init__(self, crash_at: str = "", marker: str = ""):
        if crash_at and crash_at not in POINTS:
            raise ValueError(f"CRASH_AT must be one of {', '.join(POINTS)}")
        self.crash_at, self.marker = crash_at, pathlib.Path(marker or f"/tmp/crash-{crash_at}")
        self.die = lambda: os._exit(137)          # tests replace this

    def hit(self, point: str) -> None:
        if point != self.crash_at or self.marker.exists():
            return
        self.marker.write_text(point)
        self.die()
