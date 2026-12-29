"""A person decides. The request can wait for days without a running server.

The wait is a database record plus a deadline that is checked every minute, on
a laptop and on AWS. The rules:

  * the approver sees facts from the system, never the agent's words,
  * nobody approves their own request,
  * no answer in time: it moves up to a second, senior approver,
  * an approved refund goes through the same code as any other refund.
"""
from __future__ import annotations

from ..core import keys
from ..core.clock import now, stamp
from ..core.journal import Audit, message, outbox
from ..core.ports import Conflict, Put, Table
from ..core.tenants import TENANTS
from ..integrations.mail import email
from ..security.identity import Handoff, NotAllowed, Principal
from .shop import NotPossible, Plan

HOUR = 3600


def request_ops(approval_id: str, who: Handoff, tool: str, args: dict, p: Plan, facts: dict) -> list[Put]:
    deadline = now() + TENANTS[who.tenant].approval_hours * HOUR
    return [Put({"pk": keys.shop(who.tenant), "sk": f"APPROVAL#{approval_id}", "id": approval_id,
                 "gpk": "APPROVALS#waiting", "gsk": stamp(deadline), "status": "waiting", "level": 1,
                 "tenant": who.tenant, "requested_by": who.user_id, "agent": who.agent,
                 "conversation_id": who.conversation_id, "tool": tool, "args": args,
                 "summary": p.summary, "facts": facts, "cents": p.refund_cents,
                 "at": now(), "deadline": deadline})]


class Approvals:
    def __init__(self, table: Table, audit: Audit):
        self.table, self.audit = table, audit

    def waiting(self, who: Principal) -> list[dict]:
        self._staff(who)
        return [a for a in self.table.query(keys.shop(who.tenant), "APPROVAL#")
                if a["status"] == "waiting"]

    @staticmethod
    def _staff(who: Principal) -> None:
        if who.role not in ("approver", "senior_approver"):
            raise NotAllowed("Only an approver can do this.")

    def decide(self, who: Principal, approval_id: str, approve: bool, reason: str = "") -> dict:
        self._staff(who)
        a = self.table.get(keys.shop(who.tenant), f"APPROVAL#{approval_id}")
        if not a:
            raise NotPossible("No such request.")
        if a["requested_by"] == who.user_id:
            raise NotAllowed("You cannot decide on your own request.")
        if a["level"] == 2 and who.role != "senior_approver":
            raise NotAllowed("This one has moved up to a senior approver.")
        if a["status"] != "waiting":
            raise NotPossible("Someone already decided this one.")
        if not approve and not reason.strip():
            raise NotPossible("Give a reason, because the customer will see it.")
        a = {k: v for k, v in a.items() if k not in ("gpk", "gsk")}
        a |= {"status": "approved" if approve else "rejected", "decided_by": who.user_id,
              "decided_at": now(), "reason": reason}
        ops = [Put(a), *self.audit.ops(who.tenant, a["conversation_id"], who.user_id,
                                       a["status"], approval=approval_id, reason=reason)]
        if approve:
            ops.append(outbox("events", {"type": "approved", "tenant": who.tenant, "id": approval_id}))
        else:
            ops += [message(who.tenant, a["conversation_id"], "update", f"Your request was not approved. Reason: {reason}"),
                    email(who.tenant, a["conversation_id"], "rejected")]
        try:
            self.table.write(*ops)
        except Conflict as e:
            raise NotPossible("Someone already decided this one.") from e
        return a

    def carry_out(self, gate, tenant: str, approval_id: str) -> None:
        """Runs from the queue after a yes. Safe to run twice."""
        pk, sk = keys.shop(tenant), f"APPROVAL#{approval_id}"
        a = self.table.get(pk, sk)
        if a["status"] != "approved":
            return
        try:
            gate.commit(a["tool"], a["args"], tenant=tenant, user_id=a["requested_by"],
                        agent=a["agent"], chain=a["conversation_id"],
                        idempotency=(pk, f"DONE#{approval_id}"), approval=a)
            text = f"Good news: your request was approved. {a['summary']}"
            self.table.write(message(tenant, a["conversation_id"], "update", text))
        except NotPossible as e:                   # the order changed while waiting
            self.table.write(
                Put({**a, "status": "failed", "reason": str(e)}),
                email(tenant, a["conversation_id"], "failed"),
                message(tenant, a["conversation_id"], "update",
                        f"Your request was approved but could not be carried out: {e} "
                        "A person will contact you."))

    def move_up_late_ones(self) -> int:
        """No answer in time: a senior approver gets it, with a new deadline."""
        late = self.table.due("APPROVALS#waiting", stamp())
        for a in late:
            deadline = now() + TENANTS[a["tenant"]].approval_hours * HOUR
            try:
                self.table.write(
                    Put({**a, "level": 2, "deadline": deadline, "gsk": stamp(deadline)}),
                    *self.audit.ops(a["tenant"], a["conversation_id"], "system",
                                    "moved to a senior approver", approval=a["id"]))
            except Conflict:
                continue
        return len(late)
