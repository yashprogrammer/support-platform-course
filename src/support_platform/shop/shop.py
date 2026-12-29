"""The shop's rules for changing an order. Pure functions: data in, plan out.

`plan()` works out exactly what an action would do, without saving anything.

The rules follow the τ²-bench retail tools (MIT, © 2025 Sierra Research).
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field

CANCEL_REASONS = ("no longer needed", "ordered by mistake")
WRITES = ("cancel_pending_order", "return_delivered_order_items")


class NotPossible(Exception):
    """The shop's rules do not allow this. The text is safe to show."""


@dataclass
class Plan:
    tool: str
    summary: str                       # one plain sentence, built from facts
    order: dict | None = None          # the order after the change
    user: dict | None = None           # the customer after the change
    refund_cents: int = 0              # what the shop would send back
    money: list[dict] = field(default_factory=list)   # payments to carry out
    facts: dict = field(default_factory=dict)         # shown to people


def cents(amount: float) -> int:
    return round(amount * 100)


def usd(c: int) -> str:
    return f"${c / 100:,.2f}"


def _is_gift(user: dict, method: str) -> bool:
    if method not in user["payment_methods"]:
        raise NotPossible("That payment method is not on this account.")
    return user["payment_methods"][method]["source"] == "gift_card"


def _named(user: dict, method: str) -> str:
    """How a person would call it: "Visa ending 9212", not credit_card_7815826."""
    m = user["payment_methods"][method]
    if m["source"] == "credit_card":
        return f"{m['brand'].title()} ending {m['last_four']}"
    return {"gift_card": "gift card", "paypal": "PayPal"}[m["source"]]


def _move(user: dict, method: str, amount_cents: int, later: bool = False) -> dict:
    """One money movement. Positive = back to the customer. A gift card is
    updated on the spot; anything else is carried out by the payment worker."""
    gift = _is_gift(user, method)
    if gift and not later:
        card = user["payment_methods"][method]
        balance = cents(card["balance"]) + amount_cents
        if balance < 0:
            raise NotPossible("The gift card balance is too low for this.")
        card["balance"] = balance / 100
    return {"method": method, "cents": amount_cents, "done": gift and not later}


def _entry(kind: str, amount_cents: int, method: str) -> dict:
    return {"transaction_type": kind, "amount": amount_cents / 100,
            "payment_method_id": method}


def _paid_by_method(order: dict) -> dict[str, int]:
    """What the shop still holds, per payment method."""
    net: Counter = Counter()
    for p in order["payment_history"]:
        sign = 1 if p["transaction_type"] == "payment" else -1
        net[p["payment_method_id"]] += sign * cents(p["amount"])
    return {m: c for m, c in net.items() if c > 0}


def _pick(order: dict, item_ids: list[str]) -> list[int]:
    """Positions of these items in the order (the same id can appear twice)."""
    if not item_ids:
        raise NotPossible("Name at least one item.")
    left, found = list(range(len(order["items"]))), []
    for item_id in item_ids:
        i = next((i for i in left if order["items"][i]["item_id"] == item_id), None)
        if i is None:
            raise NotPossible(f"Item {item_id} is not in this order.")
        left.remove(i)
        found.append(i)
    return found


def plan(tool: str, args: dict, *, order: dict | None, user: dict,
         products: dict | None = None) -> Plan:
    """Work out the change, or raise NotPossible with the reason."""
    order, user = deepcopy(order), deepcopy(user)
    if order is None:
        raise NotPossible("Order not found.")
    oid, status = order["order_id"], order["status"]
    if tool == "cancel_pending_order":
        if status != "pending":
            raise NotPossible(f"Order {oid} is '{status}'. Only a pending order can be cancelled.")
        if args.get("reason") not in CANCEL_REASONS:
            raise NotPossible("The reason must be 'no longer needed' or 'ordered by mistake'.")
        money = [_move(user, m, c) for m, c in _paid_by_method(order).items()]
        order["payment_history"] += [_entry("refund", m["cents"], m["method"]) for m in money]
        order["status"], order["cancel_reason"] = "cancelled", args["reason"]
        total = sum(m["cents"] for m in money)
        return Plan(tool, f"Cancel order {oid} and refund {usd(total)}.", order, user, total, money,
                    {"order_id": oid, "refund": usd(total), "reason": args["reason"],
                     "refund_to": ", ".join(_named(user, m["method"]) for m in money)})
    if tool == "return_delivered_order_items":
        if status != "delivered":
            raise NotPossible(f"Order {oid} is '{status}'. Only a delivered order can be returned.")
        method = args["payment_method_id"]
        if not _is_gift(user, method) and method != order["payment_history"][0]["payment_method_id"]:
            raise NotPossible("Refunds go to the original payment method or a gift card.")
        items = [order["items"][i] for i in _pick(order, args["item_ids"])]
        total = sum(cents(i["price"]) for i in items)
        if "amount" in args:                       # the amount the agent worked out
            total = cents(args["amount"])
        order |= {"status": "return requested", "return_items": sorted(args["item_ids"]),
                  "return_payment_method_id": method}
        names = ", ".join(i["name"] for i in items)
        return Plan(tool, f"Return {names} from order {oid} and refund {usd(total)} to your {_named(user, method)}.",
                    order, user, total, [_move(user, method, total, later=True)],
                    {"order_id": oid, "items": names, "refund": usd(total), "refund_to": _named(user, method)})
    raise NotPossible(f"Unknown action {tool}.")

