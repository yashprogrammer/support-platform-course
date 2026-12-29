"""Traces: every step of a chat in Langfuse, to see why the AI answered as it
did. Off unless TRACE=langfuse.

Everything the customer writes goes out as it is. That is fine for our invented
customers, not for real ones: 16 Tracing and audit solves this.
"""
from __future__ import annotations

from functools import cache

from .keys import digest

_on = False


def turn_on(name: str) -> None:
    global _on
    _on = name == "langfuse"


@cache
def _handler():
    from langfuse.langchain import CallbackHandler
    return CallbackHandler()


def traced(run: dict) -> dict:
    """Extra run config: one trace per customer message, grouped by chat."""
    if not _on:
        return {}
    return {"callbacks": [_handler()], "run_name": "support run", "metadata": {
        "langfuse_session_id": run["conversation_id"], "langfuse_user_id": digest(run["tenant"], run["user_id"]),
        "langfuse_tags": [run["tenant"]], "run_id": run["id"]}}
