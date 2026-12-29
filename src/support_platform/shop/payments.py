"""Moving money: the outbox relay and the payment worker.

The refund and its event were saved together, so no refund is ever forgotten.
Delivery is "at least once", so the worker may see the same refund twice. The
payment provider gets the same ID every time and pays once.
"""
from __future__ import annotations

import logging
from typing import Protocol

from ..core import keys
from ..core.clock import now, stamp
from ..core.faults import Faults
from ..core.journal import message
from ..core.ports import Conflict, Delete, Put, Queue, Table
from ..integrations.mail import email
from .shop import cents, usd


def relay(table: Table, queue: Queue, limit: int = 50) -> int:
    """Send saved events to their queues. Crash between send and delete? The
    event is sent again, and every consumer can handle that."""
    waiting = table.due("OUTBOX#unsent", stamp(), limit)
    for e in waiting:
        queue.send(e["queue"], e["body"])
        table.write(Delete(e["pk"], e["sk"]))
    return len(waiting)


log = logging.getLogger(__name__)


class Provider(Protocol):
    def move(self, key: str, method: str, amount_cents: int) -> str: ...


class MockProvider:
    """A pretend bank. Like the real ones, it remembers each key it has seen."""

    def __init__(self, table: Table, fail_times: int = 0):
        self.table, self.fail_times = table, fail_times

    def move(self, key, method, amount_cents):
        if self.fail_times > 0:
            self.fail_times -= 1
            raise ConnectionError("The bank is not answering")
        self.table.increment("BANK#CALLS", key, "calls", 1)
        try:
            self.table.write(Put({"pk": "BANK", "sk": key, "method": method,
                                  "cents": amount_cents, "at": now()}))
            log.info("BANK: paid $%.2f, payment number %s", amount_cents / 100, key)
        except Conflict:                           # the same answer as the first time
            log.info("BANK: payment number %s is already paid, nothing to do", key)
        return f"bank_{key}"


class PaymentWorker:
    def __init__(self, table: Table, provider: Provider, faults: Faults | None = None):
        self.table, self.provider, self.faults = table, provider, faults or Faults()

    def handle(self, body: dict) -> None:
        tenant, sk = body["tenant"], f"REFUND#{body['refund_id']}"
        refund = self.table.get(keys.shop(tenant), sk)
        if refund["status"] == "paid":
            return
        for i, m in enumerate(refund["money"]):
            if not m["done"] and not m["method"].startswith("gift_card"):
                self.provider.move(f"{refund['id']}-{i}", m["method"], m["cents"])
        self.faults.hit("after_provider_paid")
        for _ in range(6):
            refund = self.table.get(keys.shop(tenant), sk)
            if refund["status"] == "paid":
                return
            user = self.table.get(keys.shop(tenant), f"USER#{refund['user_id']}")
            ops, credited = [], False
            for m in refund["money"]:
                if not m["done"] and m["method"].startswith("gift_card"):
                    card = user["payment_methods"][m["method"]]
                    card["balance"] = (cents(card["balance"]) + m["cents"]) / 100
                    credited = True
                m["done"] = True
            back = sum(m["cents"] for m in refund["money"])
            text = (f"Your refund of {usd(back)} for order {refund['order_id']} is on its way."
                    if back > 0 else f"The payment for order {refund['order_id']} is complete.")
            ops += [Put({**refund, "status": "paid", "paid_at": now()}),
                    message(tenant, refund["conversation_id"], "update", text)]
            if back > 0:
                ops.append(email(tenant, refund["conversation_id"], "refund", order=refund["order_id"], amount=usd(back)))
            if credited:
                ops.append(Put(user))
            try:
                return self.table.write(*ops)
            except Conflict:
                continue
        raise Conflict(refund["id"])               # the queue will try again
