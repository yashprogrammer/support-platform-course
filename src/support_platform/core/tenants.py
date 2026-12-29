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

    @property
    def folder(self):
        return ROOT / "data" / "shops" / self.id

    @property
    def policy(self) -> str:
        return _read(self.id)


@cache
def _read(tenant_id: str) -> str:
    return (ROOT / "data" / "shops" / tenant_id / "policy.md").read_text()


TENANTS = {t.id: t for t in (
    Tenant("everyday-store", "Everyday Store"),     # the original τ²-bench rules
    Tenant("urban-nest", "Urban Nest"),             # stricter: 30 days, $200 limit
)}
