"""When a person takes over a chat.

A chat with an open ticket belongs to the team. What the customer writes then
goes to the staff page and no agent answers. It returns to the assistant when
staff close the ticket, or when the customer asks for that.

The ticket is the only record of who has the chat, so the two pages and the API
can never disagree.
"""
from __future__ import annotations

from contextlib import suppress

from ..agents.runs import ticket
from ..core import keys
from ..core.clock import now
from ..core.journal import Audit, message
from ..core.ports import Conflict, Put, Table
from ..integrations.mail import email
from ..security.identity import NotAllowed, Principal
from .shop import NotPossible

WHY = {
    "customer": "The customer asked for a person",
    "intake": "Asked for a person, or it sounds serious",
    "no_evidence": "No help article answers the question",
    "answer_check": "The reply did not pass its check, so it was not sent",
    "untrusted_document": "A help article looks tampered with",
    "service_down": "One of our systems did not answer",
    "risky_change": "The change looked risky",
    "agent_off": "The agent for this is switched off",
    "run_failed": "The assistant failed several times",
    "not_resolved": "The assistant could not solve it",
    "BudgetSpent": "Today's AI budget is used up",
    "NoModel": "No AI model answered",
}


class Helpdesk:
    def __init__(self, table: Table, audit: Audit):
        self.table, self.audit = table, audit

    def ticket(self, tenant: str, conversation_id: str) -> dict | None:
        """The open ticket of this chat, if a person has it."""
        t = self.table.get(keys.shop(tenant), f"TICKET#{conversation_id}")
        return t if t and t.get("state", "open") == "open" else None

    # ------------------------------------------------------------ the customer
    def ask(self, c: dict) -> None:
        """The "Talk to a person" button."""
        if not self.ticket(c["tenant"], c["id"]):
            self.table.write(ticket(c["tenant"], c["id"], c["user_id"], "customer"), message(
                c["tenant"], c["id"], "update", "You asked for a person. Someone from the team will reply in this chat."))

    def write(self, c: dict, text: str, send_id: str | None = None) -> bool:
        """False if no person has this chat, so the assistant should answer."""
        if not (t := self.ticket(c["tenant"], c["id"])):
            return False
        once = [Put({"pk": keys.user(c["tenant"], c["user_id"]), "sk": f"SENT#{send_id}"})] if send_id else []
        with suppress(Conflict):                          # the page sent it twice
            self.table.write(*once, message(c["tenant"], c["id"], "customer", text, to_person=True),
                             Put({**t, "waiting": True, "at": now()}, force=True))
        return True

    def back_to_assistant(self, c: dict) -> None:
        if t := self.ticket(c["tenant"], c["id"]):
            self._close(t, c["tenant"], "You are back with the assistant.")

    # ------------------------------------------------------------ the team
    def open_tickets(self, who: Principal) -> list[dict]:
        """Customers who wait for an answer come first, the longest wait on top."""
        self._staff(who)
        found = [t for t in self.table.query(keys.shop(who.tenant), "TICKET#") if t.get("state", "open") == "open"]
        return [self._view(who.tenant, t) for t in sorted(found, key=lambda t: (not t.get("waiting", True), t["at"]))]

    def read(self, who: Principal, conversation_id: str) -> dict:
        t = self._mine(who, conversation_id)
        rows = self.table.query(keys.conversation(who.tenant, conversation_id), "MSG#")
        return self._view(who.tenant, t) | {"messages": [{k: m.get(k) for k in ("role", "text", "at", "by")} for m in rows]}

    def reply(self, who: Principal, conversation_id: str, text: str) -> None:
        t = self._mine(who, conversation_id)
        if not text.strip():
            raise NotPossible("Write a reply first.")
        first = t.get("waiting", True)                    # one email, not one per line
        self.table.write(message(who.tenant, conversation_id, "staff", text.strip(), by=who.user_id.title()),
                         *([email(who.tenant, conversation_id, "reply")] if first else []),
                         Put({**t, "waiting": False, "at": now()}, force=True))
        self.audit.add(who.tenant, conversation_id, who.user_id, "answered the customer")

    def close(self, who: Principal, conversation_id: str) -> None:
        t = self._mine(who, conversation_id)
        self._close(t, who.tenant, "The team has finished here. The assistant answers again if you need anything else.")
        self.audit.add(who.tenant, conversation_id, who.user_id, "gave the chat back to the assistant")

    # ------------------------------------------------------------ small helpers
    @staticmethod
    def _staff(who: Principal) -> None:
        if who.role not in ("approver", "senior_approver"):
            raise NotAllowed("Only the support team can do this.")

    def _mine(self, who: Principal, conversation_id: str) -> dict:
        self._staff(who)
        if not (t := self.ticket(who.tenant, conversation_id)):
            raise NotPossible("This chat is not waiting for a person.")
        return t

    def _close(self, t: dict, tenant: str, news: str) -> None:
        self.table.write(Put({**t, "state": "closed", "at": now()}, force=True),
                         message(tenant, t["conversation_id"], "update", news))

    def _view(self, tenant: str, t: dict) -> dict:
        user = self.table.get(keys.shop(tenant), f"USER#{t['user_id']}")
        name = f"{user['name']['first_name']} {user['name']['last_name']}" if user else t["user_id"]
        return {"conversation_id": t["conversation_id"], "customer": name, "waiting": t.get("waiting", True),
                "reason": WHY.get(t["reason"], t["reason"]), "at": t["at"]}
