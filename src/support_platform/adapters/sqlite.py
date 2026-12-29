"""The laptop version: one SQLite file."""
from __future__ import annotations

import json
import pathlib
import sqlite3
import threading
from contextlib import contextmanager

from langgraph.checkpoint.sqlite import SqliteSaver

from ..core.config import Settings
from ..core.ports import Conflict, Put

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  pk TEXT, sk TEXT, gpk TEXT, gsk TEXT, body TEXT NOT NULL, PRIMARY KEY (pk, sk));
CREATE INDEX IF NOT EXISTS due ON items (gpk, gsk);
"""


class Database:
    """One connection per thread; every write takes the lock up front."""

    def __init__(self, path: str):
        self.path, self.local = path, threading.local()
        pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.conn.executescript(SCHEMA)

    @property
    def conn(self) -> sqlite3.Connection:
        if not hasattr(self.local, "conn"):
            c = sqlite3.connect(self.path, timeout=15, isolation_level=None)
            c.execute("PRAGMA journal_mode=WAL")
            c.execute("PRAGMA synchronous=NORMAL")
            self.local.conn = c
        return self.local.conn

    @contextmanager
    def transaction(self):
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self.conn
        except BaseException:
            self.conn.execute("ROLLBACK")
            raise
        self.conn.execute("COMMIT")


def _read(c, pk: str, sk: str) -> dict | None:
    row = c.execute("SELECT body FROM items WHERE pk=? AND sk=?", (pk, sk)).fetchone()
    return json.loads(row[0]) if row else None


def _store(c, item: dict) -> None:
    c.execute("INSERT OR REPLACE INTO items VALUES (?,?,?,?,?)",
              (item["pk"], item["sk"], item.get("gpk"), item.get("gsk"), json.dumps(item)))


class SqliteTable:
    def __init__(self, db: Database):
        self.db = db

    def get(self, pk, sk):
        return _read(self.db.conn, pk, sk)

    def query(self, pk, prefix="", limit=1000, newest_first=False):
        rows = self.db.conn.execute(
            "SELECT body FROM items WHERE pk=? AND sk>=? AND sk<? ORDER BY sk "
            + ("DESC" if newest_first else "ASC") + " LIMIT ?",
            (pk, prefix, prefix + "\U0010ffff", limit))
        return [json.loads(r[0]) for r in rows]

    def due(self, gpk, upto, limit=100):
        rows = self.db.conn.execute(
            "SELECT body FROM items WHERE gpk=? AND gsk<=? ORDER BY gsk LIMIT ?",
            (gpk, upto, limit))
        return [json.loads(r[0]) for r in rows]

    def write(self, *ops):
        with self.db.transaction() as c:
            for op in ops:
                if isinstance(op, Put):
                    old, have = _read(c, op.item["pk"], op.item["sk"]), op.item.get("v", 0)
                    if not op.force and (old or {}).get("v", 0) != have:
                        raise Conflict(f"{op.item['pk']} {op.item['sk']}")
                    _store(c, {**op.item, "v": have + 1})
        for op in ops:
            if isinstance(op, Put):
                op.item["v"] = op.item.get("v", 0) + 1


def open_sqlite(cfg: Settings):
    from . import Storage
    db = Database(cfg.sqlite_path)
    steps = sqlite3.connect(cfg.sqlite_path + "-steps", check_same_thread=False, timeout=15)
    steps.execute("PRAGMA journal_mode=WAL")
    saver = SqliteSaver(steps)
    saver.setup()
    return Storage(SqliteTable(db), saver)
