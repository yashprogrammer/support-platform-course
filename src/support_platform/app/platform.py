"""Puts all the parts together. The only place that knows every part."""
from __future__ import annotations

from dataclasses import dataclass

from ..adapters import Storage, open_storage
from ..agents.agents import Team, shop_tools
from ..agents.engine import Engine
from ..agents.runs import Runs
from ..agents.toolgate import ToolGate
from ..ai.checks import Checks, build_checks
from ..ai.models import ModelGateway
from ..core import tracing
from ..core.config import Settings
from ..core.faults import Faults
from ..core.journal import Audit
from ..integrations.courier import Courier
from ..integrations.mail import Mailer
from ..integrations.pins import approved
from ..knowledge.documents import Library
from ..knowledge.reader import LlamaParse
from ..knowledge.search import Search, build_search
from ..security.gate import PolicyGate
from ..security.identity import Identity, build_identity
from ..security.people import People, build_people
from ..shop.approvals import Approvals
from ..shop.helpdesk import Helpdesk
from ..shop.payments import MockProvider, PaymentWorker


@dataclass
class Platform:
    cfg: Settings
    storage: Storage
    identity: Identity
    policy: PolicyGate
    checks: Checks
    search: Search
    models: ModelGateway
    audit: Audit
    gate: ToolGate
    runs: Runs
    approvals: Approvals
    helpdesk: Helpdesk
    people: People
    library: Library
    payments: PaymentWorker
    mailer: Mailer
    team: Team
    engine: Engine
    faults: Faults


def build(cfg: Settings | None = None, *, model_factory=None, checks: Checks | None = None, parser=None) -> Platform:
    cfg = cfg or Settings.from_env()
    if issues := cfg.problems():
        raise RuntimeError("Unsafe production settings: " + "; ".join(issues))
    storage = open_storage(cfg)
    table = storage.table
    identity, policy, audit = build_identity(cfg), PolicyGate(), Audit(table)
    tracing.turn_on(cfg.trace)
    checks = checks or build_checks(cfg)
    search = build_search(cfg, table)
    models = ModelGateway(table, cfg, model_factory)
    courier = Courier(cfg.courier_mcp_url, cfg.courier_mcp_key)
    faults = Faults(cfg.crash_at, f"{cfg.sqlite_path}.crashed-{cfg.crash_at}" if cfg.crash_at else "")
    gate = ToolGate(table, identity, policy, checks, search, audit, courier, faults)
    runs = Runs(table, cfg.lease_seconds, cfg.max_attempts)
    team = Team(gate, models, identity, table, storage.checkpointer, approved(shop_tools(gate)))
    return Platform(
        cfg, storage, identity, policy, checks, search, models, audit, gate, runs, Approvals(table, audit),
        Helpdesk(table, audit), build_people(cfg, table, audit),
        Library(table, storage.queue, storage.files, search, models, checks, audit,
                parser or LlamaParse(cfg.llama_cloud_api_key, cfg.llama_cloud_url)),
        PaymentWorker(table, MockProvider(table), faults),
        Mailer(cfg.email_mcp_url, cfg.resend_api_key, cfg.email_to, cfg.email_from, cfg.site_url, audit), team,
        Engine(table, runs, team, checks, search, models, identity), faults)
