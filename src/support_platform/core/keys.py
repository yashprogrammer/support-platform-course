"""Every database key in one place. The tenant is always the first part, so a
query can never cross from one shop into another."""
from __future__ import annotations

import hashlib
import json
import uuid


def shop(tenant: str) -> str:
    return f"T#{tenant}"


def user(tenant: str, user_id: str) -> str:
    return f"T#{tenant}#U#{user_id}"


def conversation(tenant: str, conversation_id: str) -> str:
    return f"T#{tenant}#C#{conversation_id}"


def run(tenant: str, run_id: str) -> str:
    return f"T#{tenant}#R#{run_id}"


def docs(tenant: str, version: str) -> str:
    return f"T#{tenant}#DOCS#{version}"


def places(tenant: str) -> str:
    return f"T#{tenant}#PLACES"


def cache(tenant: str, version: str) -> str:
    return f"T#{tenant}#FAQ#{version}"


def audit(tenant: str) -> str:
    return f"T#{tenant}#AUDIT"


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:16]}"


def digest(*parts) -> str:
    """The same input always gives the same short id (used for idempotency)."""
    text = json.dumps(parts, sort_keys=True, default=str)
    return hashlib.sha256(text.encode()).hexdigest()[:20]
