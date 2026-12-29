"""Record-keeping, all built from `Put` operations so it can join any transaction.

  message()  what the customer sees in the chat
  event()    progress of one run (the page shows these) and its evidence
  outbox()   "this must happen next": saved together with the change that
             caused it, then delivered to a queue by the worker
  audit      an append-only list where every entry carries the hash of the one
             before it, so an edited or deleted entry breaks the chain
"""
from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime

from . import keys
from .clock import now, stamp
from .ports import Conflict, Put, Table


def _sk(prefix: str) -> str:
    return f"{prefix}#{stamp()}#{uuid.uuid4().hex[:6]}"


def message(tenant: str, conversation_id: str, role: str, text: str, **extra) -> Put:
    """`role`: customer | assistant | update (news from outside the chat)."""
    return Put({"pk": keys.conversation(tenant, conversation_id), "sk": _sk("MSG"),
                "role": role, "text": text, "at": now(), **extra})


def event(tenant: str, run_id: str, kind: str, text: str, **data) -> Put:
    return Put({"pk": keys.run(tenant, run_id), "sk": _sk("EV"), "kind": kind,
                "text": text, "at": now(), "data": data})


def outbox(queue: str, body: dict) -> Put:
    event_id = keys.new_id("ev")
    return Put({"pk": "OUTBOX", "sk": event_id, "gpk": "OUTBOX#unsent", "gsk": stamp(),
                "queue": queue, "body": {**body, "event_id": event_id}})


class Audit:
    """One chain per conversation, so busy shops do not queue for one record.
    On AWS the entries are also copied to S3 with Object Lock."""

    def __init__(self, table: Table):
        self.table = table

    @staticmethod
    def _pk(tenant: str, chain: str) -> str:
        return f"{keys.audit(tenant)}#{chain}"

    @staticmethod
    def _hash(entry: dict) -> str:
        body = {k: v for k, v in entry.items() if k not in ("hash", "v", "pk", "sk")}
        return hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()

    def ops(self, tenant: str, chain: str, who: str, what: str, **facts) -> list[Put]:
        """The writes that add one entry. If another entry gets in first, the
        transaction fails with Conflict and the caller tries again."""
        pk = self._pk(tenant, chain)
        head = self.table.get(pk, "HEAD") or {"pk": pk, "sk": "HEAD", "seq": 0, "hash": ""}
        entry = {"seq": head["seq"] + 1, "at": stamp(), "who": who, "what": what,
                 "facts": json.dumps(facts, sort_keys=True, default=str), "prev": head["hash"]}
        entry["hash"] = self._hash(entry)
        return [Put({"pk": pk, "sk": f"E#{entry['seq']:08d}", **entry}),
                Put({**head, "seq": entry["seq"], "hash": entry["hash"]})]

    def add(self, tenant: str, chain: str, who: str, what: str, **facts) -> None:
        for _ in range(8):
            try:
                return self.table.write(*self.ops(tenant, chain, who, what, **facts))
            except Conflict:
                continue
        raise Conflict("audit chain is too busy")

    def entries(self, tenant: str, chain: str) -> list[dict]:
        return self.table.query(self._pk(tenant, chain), "E#")

    def intact(self, tenant: str, chain: str) -> bool:
        prev, entries = "", self.entries(tenant, chain)
        for i, e in enumerate(entries, 1):
            if e["seq"] != i or e["prev"] != prev or e["hash"] != self._hash(e):
                return False
            prev = e["hash"]
        head = self.table.get(self._pk(tenant, chain), "HEAD")
        return (head or {"seq": 0})["seq"] == len(entries)


def story(table: Table, tenant: str, user_id: str) -> str:
    """The audit log of a customer's newest chat, in plain lines."""
    chats = table.query(keys.user(tenant, user_id), "CONV#")
    if not chats:
        return f"{user_id} has no chats at {tenant}."
    chat, audit = max(chats, key=lambda c: c["at"])["id"], Audit(table)
    lines = [f"{datetime.fromtimestamp(float(e['at'])):%d %b %H:%M:%S}  {e['who']:22} {e['what']:24} {e['facts'][:110]}" for e in audit.entries(tenant, chat)]
    seal = "Nobody changed this log." if audit.intact(tenant, chat) else "SOMEBODY CHANGED THIS LOG."
    return "\n".join([*lines, seal] if lines else ["Nothing was changed in this chat."])


if __name__ == "__main__":                          # uv run python -m support_platform.core.journal urban-nest chen_silva_7485
    import sys

    from ..adapters import open_storage
    from .config import Settings
    print(story(open_storage(Settings.from_env()).table, *(sys.argv[1:] or ["urban-nest", "chen_silva_7485"])))
