"""Traces: every step of a run in Langfuse, to see why the agents did what they
did. Off unless TRACE=langfuse.

Private data goes out in no form. The agents already work with labels, what a
customer typed is redacted here, and the customer is only a number.
"""
from __future__ import annotations

from functools import cache

from .keys import digest
from .redact import redact

_on = False


def turn_on(name: str) -> None:
    global _on
    _on = name == "langfuse"


def _clean(data):
    if isinstance(data, str):
        return redact(data)
    if isinstance(data, dict):
        return {k: _clean(v) for k, v in data.items()}
    if isinstance(data, (list, tuple)):
        return [_clean(v) for v in data]
    return data


@cache
def _handler():
    from langfuse import Langfuse
    from langfuse.langchain import CallbackHandler
    Langfuse(mask=lambda *, data, **_: _clean(data))
    return CallbackHandler()


def traced(run: dict) -> dict:
    """Extra run config: one trace per customer message, grouped by chat."""
    if not _on:
        return {}
    return {"callbacks": [_handler()], "run_name": "support run", "metadata": {
        "langfuse_session_id": run["conversation_id"], "langfuse_user_id": digest(run["tenant"], run["user_id"]),
        "langfuse_tags": [run["tenant"]], "run_id": run["id"]}}


def flush() -> None:
    """Lambda freezes the machine after each message, so send now."""
    if _on:
        from langfuse import get_client
        get_client().flush()
