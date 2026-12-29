"""The laptop version: one SQLite file holds the table and the queues."""
from __future__ import annotations

import base64
import json
import mimetypes
import pathlib
import shutil
import sqlite3
import threading
import uuid
from contextlib import contextmanager

from langgraph.checkpoint.sqlite import SqliteSaver

from ..core.clock import now
from ..core.config import Settings
from ..core.ports import Check, Conflict, Delete, Message, Put

SCHEMA = """
CREATE TABLE IF NOT EXISTS items (
  pk TEXT, sk TEXT, gpk TEXT, gsk TEXT, body TEXT NOT NULL, PRIMARY KEY (pk, sk));
CREATE INDEX IF NOT EXISTS due ON items (gpk, gsk);
CREATE TABLE IF NOT EXISTS queue (
  id TEXT PRIMARY KEY, name TEXT, body TEXT, visible REAL, receipt TEXT,
  receives INTEGER DEFAULT 0, dead INTEGER DEFAULT 0);
CREATE INDEX IF NOT EXISTS visible ON queue (name, dead, visible);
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
                elif isinstance(op, Delete):
                    c.execute("DELETE FROM items WHERE pk=? AND sk=?", (op.pk, op.sk))
                elif isinstance(op, Check):
                    old = _read(c, op.pk, op.sk) or {}
                    if any(old.get(k) != v for k, v in op.equals.items()):
                        raise Conflict(f"check failed: {op.pk} {op.sk}")
        for op in ops:
            if isinstance(op, Put):
                op.item["v"] = op.item.get("v", 0) + 1

    def increment(self, pk, sk, field, by, ceiling=None):
        with self.db.transaction() as c:
            item = _read(c, pk, sk) or {"pk": pk, "sk": sk}
            total = item.get(field, 0) + by
            if ceiling is not None and by > 0 and total > ceiling:
                return False
            _store(c, {**item, field: total})
            return True


class SqliteQueue:
    def __init__(self, db: Database, visibility: float = 30, max_receives: int = 5):
        self.db, self.visibility, self.max_receives = db, visibility, max_receives

    def send(self, queue, body, delay=0):
        with self.db.transaction() as c:
            c.execute("INSERT INTO queue (id,name,body,visible) VALUES (?,?,?,?)",
                      (uuid.uuid4().hex, queue, json.dumps(body), now() + delay))

    def receive(self, queue):
        with self.db.transaction() as c:
            c.execute("UPDATE queue SET dead=1 WHERE name=? AND dead=0 AND visible<=? "
                      "AND receives>=?", (queue, now(), self.max_receives))
            row = c.execute("SELECT id, body, receives FROM queue WHERE name=? AND dead=0 "
                            "AND visible<=? ORDER BY visible LIMIT 1", (queue, now())).fetchone()
            if not row:
                return None
            receipt = uuid.uuid4().hex
            c.execute("UPDATE queue SET visible=?, receipt=?, receives=receives+1 WHERE id=?",
                      (now() + self.visibility, receipt, row[0]))
        return Message(queue, json.loads(row[1]), receipt, row[2] + 1)

    def ack(self, message):
        with self.db.transaction() as c:
            c.execute("DELETE FROM queue WHERE receipt=?", (message.receipt,))

    def _count(self, queue, dead):
        return self.db.conn.execute("SELECT COUNT(*) FROM queue WHERE name=? AND dead=?",
                                    (queue, dead)).fetchone()[0]

    def depth(self, queue):
        return self._count(queue, 0)

    def dead(self, queue):
        return [json.loads(r[0]) for r in self.db.conn.execute(
            "SELECT body FROM queue WHERE name=? AND dead=1", (queue,))]


class LocalFiles:
    """Files in a folder. The browser sends them to our own API here."""

    def __init__(self, folder: str):
        self.folder = pathlib.Path(folder)

    def put(self, key, data, mime):
        (self.folder / key).parent.mkdir(parents=True, exist_ok=True)
        (self.folder / key).write_bytes(data)

    def get(self, key):
        return (self.folder / key).read_bytes()

    def has(self, key):
        return (self.folder / key).is_file()

    def delete(self, prefix):
        shutil.rmtree(self.folder / prefix, ignore_errors=True)

    def link(self, key, download_as=""):
        kind = mimetypes.guess_type(key)[0] or "application/octet-stream"
        return f"data:{kind};base64,{base64.b64encode(self.get(key)).decode()}"

    def upload_form(self, key, max_bytes):
        return {"url": f"/v1/documents/{key.split('/')[1]}/file", "fields": None}


def open_sqlite(cfg: Settings):
    from . import Storage, open_files
    db = Database(cfg.sqlite_path)
    steps = sqlite3.connect(cfg.sqlite_path + "-steps", check_same_thread=False, timeout=15)
    steps.execute("PRAGMA journal_mode=WAL")
    saver = SqliteSaver(steps)
    saver.setup()
    return Storage(SqliteTable(db), SqliteQueue(db, cfg.visibility_seconds), saver, open_files(cfg))
