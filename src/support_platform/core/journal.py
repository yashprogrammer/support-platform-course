"""Record-keeping, all built from `Put` operations so it can join any transaction.

  message()  what the customer sees in the chat
  event()    progress of one run (the page shows these) and its evidence
"""
from __future__ import annotations

import uuid

from . import keys
from .clock import now, stamp
from .ports import Put


def _sk(prefix: str) -> str:
    return f"{prefix}#{stamp()}#{uuid.uuid4().hex[:6]}"


def message(tenant: str, conversation_id: str, role: str, text: str, **extra) -> Put:
    """`role`: customer | assistant | update (news from outside the chat)."""
    return Put({"pk": keys.conversation(tenant, conversation_id), "sk": _sk("MSG"),
                "role": role, "text": text, "at": now(), **extra})


def event(tenant: str, run_id: str, kind: str, text: str, **data) -> Put:
    return Put({"pk": keys.run(tenant, run_id), "sk": _sk("EV"), "kind": kind,
                "text": text, "at": now(), "data": data})
