"""The shops on the platform. Money limits are NOT here: they are hard rules,
so they live in Cedar (policies/*.cedar), where no agent can reach them."""
from __future__ import annotations

from dataclasses import dataclass
from functools import cache

from .config import ROOT


@dataclass(frozen=True)
class Tenant:
    id: str
    name: str
    approval_hours: int = 24          # then the request goes to a second approver
    files: str = ""                   # use the policy and the help articles of this shop
    evaluation: bool = False          # not a real shop: no emails, and every prompt is kept for the private-data check

    @property
    def folder(self):
        return ROOT / "data" / "shops" / (self.files or self.id)

    @property
    def policy(self) -> str:
        return _read(self.files or self.id)


@cache
def _read(tenant_id: str) -> str:
    return (ROOT / "data" / "shops" / tenant_id / "policy.md").read_text()


TENANTS = {t.id: t for t in (
    Tenant("everyday-store", "Everyday Store"),     # the original τ²-bench rules
    Tenant("urban-nest", "Urban Nest"),             # stricter: 30 days, $200 limit
    Tenant("evaluation", "Everyday Store", files="everyday-store", evaluation=True),  # see scripts/evaluate_live.py
)}
