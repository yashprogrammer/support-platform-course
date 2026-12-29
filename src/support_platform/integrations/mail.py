"""Emails to customers, sent by Resend over MCP.

No agent can send an email, and no AI writes one. When a change is saved, a note
"send this email" is saved in the same transaction (the outbox, like a refund).
A background worker sends it later. So an email is never sent for a change that
did not happen, and never forgotten for one that did.

On top of the rules in outside.py, Resend gets as little as possible: an order
number and an amount. No name, no address, no card, and no words from the chat.

Every email goes to EMAIL_TO, because the customers in this demo are not real.
Without a key or without EMAIL_TO nothing is sent.
"""
from __future__ import annotations

import logging

from ..core import keys
from ..core.journal import Audit, outbox
from ..core.ports import Put
from ..core.tenants import TENANTS
from .outside import Outside, OutsideDown

log = logging.getLogger(__name__)

SEND_BACK = ("Put the items in any box, write the order number on it, and drop it at a courier point. "
             "Your refund or your new items follow after that.")
TEXTS = {                                # what happened: (subject, text)
    "cancelled": ("Order {order} is cancelled", "Your order {order} is cancelled."),
    "return": ("Your return for order {order}", f"We have your return request for order {{order}}.\n\n{SEND_BACK}"),
    "exchange": ("Your exchange for order {order}", f"We have your exchange request for order {{order}}.\n\n{SEND_BACK}"),
    "changed": ("Order {order} was changed", "Your order {order} was changed, as you asked."),
    "account": ("Your saved address was changed", "The address on your account was changed."),
    "refund": ("Your refund of {amount} is on its way", "Your refund of {amount} for order {order} is on its way."),
    "rejected": ("A decision about your request", "Your request was not approved. You can read the reason in your chat."),
    "failed": ("A person will contact you", "Your request was approved, but we could not carry it out. A person will contact you."),
    "reply": ("You have a reply from our team", "Someone from our team answered you. You can read it in your chat."),
}
AFTER = {                                # which change sends which email
    "cancel_pending_order": "cancelled",
    "return_delivered_order_items": "return",
    "exchange_delivered_order_items": "exchange",
    "modify_pending_order_address": "changed",
    "modify_pending_order_items": "changed",
    "modify_pending_order_payment": "changed",
    "modify_user_address": "account",
}


def email(tenant: str, conversation_id: str, kind: str, **facts: str) -> Put:
    """Add this to the transaction that saves the change."""
    TEXTS[kind][0].format(**facts), TEXTS[kind][1].format(**facts)         # a missing fact fails here, not later
    return outbox("events", {"type": "email", "tenant": tenant, "conversation_id": conversation_id,
                             "kind": kind, "facts": facts})


class Mailer(Outside):
    company, tool, pin = "email provider", "send-email", "resend/send-email"
    inputs = ("from", "to", "subject", "text", "idempotencyKey")

    def __init__(self, url: str, key: str, to: str, sender: str, site: str, audit: Audit, seconds: float = 15):
        super().__init__(url, key, seconds)
        self.to, self.sender, self.site, self.audit = to, sender, site, audit

    @classmethod
    def fingerprint(cls, t) -> str:
        """Only what we use: the inputs we send and what else they insist on. No AI
        reads this tool's description, so new wording there cannot change anything."""
        fields = t.inputSchema.get("properties", {})
        return keys.digest(t.name, {k: fields.get(k, {}).get("type") for k in cls.inputs},
                           sorted(t.inputSchema.get("required", [])))

    def deliver(self, note: dict) -> None:
        """Runs from the queue. An error brings the note back, and after five
        tries it is parked, which sets off an alarm. A second try cannot send the
        email twice: Resend remembers the note's number for a day."""
        if not (self.key and self.to) or TENANTS[note["tenant"]].evaluation:
            return log.info("email is off, not sent: %s", note["kind"])
        subject, text = (part.format(**note["facts"]) for part in TEXTS[note["kind"]])
        shop = TENANTS[note["tenant"]].name
        worked, answer = self.ask({
            "from": f"{shop} <{self.sender}>", "to": [self.to], "subject": subject,
            "text": f"Hello,\n\n{text}\n\nOpen your chat: {self.site}\n\n{shop}\n"
                    "This is a demo shop. Nobody can read replies to this email.",
            "idempotencyKey": note["event_id"]})
        if not worked:
            log.warning("email provider said no: %s", answer.replace(self.to, "[email]")[:300])
            raise OutsideDown("the email provider refused the email")
        self.audit.add(note["tenant"], note["conversation_id"], "system", "emailed the customer", kind=note["kind"])
