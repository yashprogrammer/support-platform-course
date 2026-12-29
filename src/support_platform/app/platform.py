"""Puts all the parts together. The only place that knows every part."""
from __future__ import annotations

from dataclasses import dataclass

from ..adapters import Storage, open_storage
from ..agents.agents import Team
from ..agents.engine import Engine
from ..agents.runs import Runs
from ..agents.toolgate import ToolGate
from ..ai.models import Models
from ..core import tracing
from ..core.config import Settings
from ..integrations.courier import Courier
from ..knowledge.search import Search, build_search
from ..security.identity import Identity, build_identity


@dataclass
class Platform:
    cfg: Settings
    storage: Storage
    identity: Identity
    search: Search
    models: Models
    gate: ToolGate
    runs: Runs
    team: Team
    engine: Engine


def build(cfg: Settings | None = None, *, model_factory=None) -> Platform:
    cfg = cfg or Settings.from_env()
    if issues := cfg.problems():
        raise RuntimeError("Unsafe production settings: " + "; ".join(issues))
    storage = open_storage(cfg)
    table = storage.table
    identity = build_identity(cfg)
    tracing.turn_on(cfg.trace)
    search = build_search(cfg, table)
    models = Models(cfg, model_factory)
    courier = Courier(cfg.courier_mcp_url, cfg.courier_mcp_key)
    gate = ToolGate(table, identity, search, courier)
    runs = Runs(table)
    team = Team(gate, models, identity, storage.checkpointer)
    return Platform(
        cfg, storage, identity, search, models, gate, runs, team,
        Engine(table, runs, team, search, identity))
