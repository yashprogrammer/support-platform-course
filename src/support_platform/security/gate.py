"""The policy gate: Cedar decides allow or deny, outside the agents.

The same Cedar language runs in AWS (AgentCore Policy). There, the gateway
checks who may call which tool; the money rules still run here, next to the
database, because only our code knows the real amount.
"""
from __future__ import annotations

from dataclasses import dataclass

import cedarpy

from ..core.config import ROOT

AGENTS = {
    "supervisor": [],
    "order_agent": ["specialists", "order-readers"],
    "refund_agent": ["specialists", "order-readers"],
    "knowledge_agent": ["specialists"],
}
ACTIONS = {
    "search_help": [],
    "get_my_profile": ["ReadShop"], "get_order_details": ["ReadShop"],
    "get_product_details": ["ReadShop"], "find_products": ["ReadShop"],
    "track_parcel": ["ReadShop"], "calculate": ["ReadShop"],
    "modify_pending_order_items": ["ChangePending"],
    "modify_pending_order_payment": ["ChangePending"],
    "modify_pending_order_address": ["ChangePending"],
    "modify_user_address": ["ChangePending"],
    "cancel_pending_order": ["SendMoneyBack"],
    "return_delivered_order_items": ["SendMoneyBack", "AfterDelivery"],
    "exchange_delivered_order_items": ["SendMoneyBack", "AfterDelivery"],
    "request_refund_approval": [],
    "transfer_to_human": ["Supervise"],
    "remember_preference": ["Supervise"],
}
WHY = {
    "refund-limit": "This refund is above the shop's limit, so a person has to approve it.",
    "safety-limit": "This refund is unusually large, so a person has to approve it.",
    "return-window": "The return window for this order has closed.",
    "only-the-owner": "That belongs to someone else.",
    "switched-off-agent": "This agent has been switched off.",
}

PERSON_CAN_APPROVE = ("refund-limit", "safety-limit")


@dataclass(frozen=True)
class Ruling:
    allowed: bool
    rule: str = ""              # the Cedar rule that decided
    reason: str = ""

    @property
    def needs_person(self) -> bool:
        return self.rule in PERSON_CAN_APPROVE


def _entity(kind: str, name: str, groups: list[tuple[str, str]] = ()) -> dict:
    return {"uid": {"type": kind, "id": name}, "attrs": {},
            "parents": [{"type": k, "id": n} for k, n in groups]}


class PolicyGate:
    def __init__(self, folder=ROOT / "src" / "support_platform" / "security" / "policies"):
        self.text = "\n".join(p.read_text() for p in sorted(folder.glob("*.cedar")))
        self.entities = [_entity("Agent", a, [("AgentGroup", g) for g in gs])
                         for a, gs in AGENTS.items()]
        self.entities += [_entity("Action", a, [("Action", g) for g in gs])
                          for a, gs in ACTIONS.items()]

    def decide(self, *, agent: str, tool: str, tenant: str, **context) -> Ruling:
        facts = {"agent_disabled": False, "user": "",
                 "approved_by_person": False,
                 "refunded_today_cents": 0, **{k: v for k, v in context.items() if v is not None}}
        answer = cedarpy.is_authorized(
            {"principal": f'Agent::"{agent}"', "action": f'Action::"{tool}"',
             "resource": f'Shop::"{tenant}"', "context": facts}, self.text, self.entities)
        d = answer.diagnostics
        rules = [d.id_annotations_by_reason.get(r) or r for r in d.reasons]
        if d.errors:                                 # a broken rule never opens the gate
            return Ruling(False, "policy-error", "The policy could not be checked.")
        if answer.allowed:
            return Ruling(True, rules[0] if rules else "")
        # Report a rule nobody can approve past before one that a person can.
        rule = min(rules, key=lambda r: r in PERSON_CAN_APPROVE) if rules else "not-permitted"
        return Ruling(False, rule, WHY.get(rule, f"{agent} is not allowed to use {tool}."))
