"""How many requests one person may send per minute: a token bucket.

Each person has a bucket that refills all the time, and a request takes one
token. It lives in memory, so each API process counts alone. On AWS the API
Gateway in front adds a limit for everybody together.
"""
from __future__ import annotations

import threading
import time


class TokenBucket:
    def __init__(self, per_minute: int, clock=time.monotonic):
        self.rate, self.cap, self.clock = per_minute / 60.0, float(per_minute), clock
        self.buckets: dict[str, tuple[float, float]] = {}
        self.lock = threading.Lock()

    def allow(self, key: str) -> bool:
        with self.lock:
            now = self.clock()
            tokens, last = self.buckets.get(key, (self.cap, now))
            tokens = min(self.cap, tokens + (now - last) * self.rate)
            ok = tokens >= 1
            self.buckets[key] = (tokens - 1 if ok else tokens, now)
            return ok
