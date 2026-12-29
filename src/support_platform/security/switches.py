"""The off switch for an agent. Each shop has its own, so one shop's admin can
never stop an agent for another shop.

It is checked in three places: before every model call of an agent, before
every tool call, and on the shortcut that answers general questions.
"""
from __future__ import annotations

from ..core import keys
from ..core.ports import Put, Table


class AgentOff(Exception):
    """This agent is switched off in this shop."""


def is_off(table: Table, tenant: str, agent: str) -> bool:
    return bool((table.get(keys.shop(tenant), f"SWITCH#{agent}") or {}).get("off"))


def turn(table: Table, tenant: str, agent: str, *, on: bool) -> None:
    table.write(Put({"pk": keys.shop(tenant), "sk": f"SWITCH#{agent}", "off": not on}, force=True))
