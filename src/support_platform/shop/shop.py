"""The shop's rules for changing an order. Pure functions: data in, plan out.

`plan()` works out exactly what an action would do, without saving anything.
The same plan is shown to the customer, checked by policy and then saved, so
what they agreed to is what happens. Amounts always come from the order, never
from the model.

The rules follow the τ²-bench retail tools (MIT, © 2025 Sierra Research), with
three of their bugs fixed: changing several items at once gave them all the
last item's price, cancelling after a payment change refunded twice, and an
empty list of items was accepted.
"""
from __future__ import annotations

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field

CANCEL_REASONS = ("no longer needed", "ordered by mistake")
# These send money back, so the refund limit covers them.
WRITES = ("cancel_pending_order", "return_delivered_order_items",
          "exchange_delivered_order_items", "modify_pending_order_items",
          "modify_pending_order_payment", "modify_pending_order_address",
          "modify_user_address")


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


def _swap(order: dict, item_ids, new_item_ids, products) -> tuple[list[tuple[int, dict]], int]:
    """Match each item with its replacement. Returns pairs and the price
    difference in cents (positive = the customer pays more)."""
    if len(item_ids) != len(new_item_ids):
        raise NotPossible("Give one new item for each old item.")
    pairs, diff = [], 0
    for i, new_id in zip(_pick(order, item_ids), new_item_ids, strict=True):
        item = order["items"][i]
        variant = products[item["product_id"]]["variants"].get(new_id)
        if variant is None:
            raise NotPossible(f"{new_id} is not another option of {item['name']}.")
        if not variant["available"]:
            raise NotPossible(f"{item['name']} option {new_id} is out of stock.")
        pairs.append((i, variant))
        diff += cents(variant["price"]) - cents(item["price"])
    return pairs, diff


def _describe(variant: dict) -> str:
    return ", ".join(f"{k} {v}" for k, v in variant["options"].items())


def _money_text(diff: int) -> str:
    if diff > 0:
        return f"You pay {usd(diff)} more."
    return f"You get {usd(-diff)} back." if diff < 0 else "The price stays the same."


def plan(tool: str, args: dict, *, order: dict | None, user: dict,
         products: dict | None = None) -> Plan:
    """Work out the change, or raise NotPossible with the reason."""
    order, user = deepcopy(order), deepcopy(user)
    if tool == "modify_user_address":
        user["address"] = _address(args)
        return Plan(tool, f"Change your default address to {_one_line(user['address'])}.",
                    user=user, facts={"new_address": _one_line(user["address"])})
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
        order |= {"status": "return requested", "return_items": sorted(args["item_ids"]),
                  "return_payment_method_id": method}
        names = ", ".join(i["name"] for i in items)
        return Plan(tool, f"Return {names} from order {oid} and refund {usd(total)} to your {_named(user, method)}.",
                    order, user, total, [_move(user, method, total, later=True)],
                    {"order_id": oid, "items": names, "refund": usd(total), "refund_to": _named(user, method)})
    if tool == "exchange_delivered_order_items":
        if status != "delivered":
            raise NotPossible(f"Order {oid} is '{status}'. Only a delivered order can be exchanged.")
        method = args["payment_method_id"]
        pairs, diff = _swap(order, args["item_ids"], args["new_item_ids"], products)
        if _is_gift(user, method) and cents(user["payment_methods"][method]["balance"]) < diff:
            raise NotPossible("The gift card balance is too low for this.")
        swaps = "; ".join(f"{order['items'][i]['name']} → {_describe(v)}" for i, v in pairs)
        order |= {"status": "exchange requested", "exchange_items": sorted(args["item_ids"]),
                  "exchange_new_items": sorted(args["new_item_ids"]),
                  "exchange_payment_method_id": method, "exchange_price_difference": diff / 100}
        return Plan(tool, f"Exchange in order {oid}: {swaps}. {_money_text(diff)}", order, user,
                    max(-diff, 0), [_move(user, method, -diff, later=True)] if diff else [],
                    {"order_id": oid, "items": swaps, "difference": _money_text(diff), "payment": _named(user, method)})
    if tool == "modify_pending_order_items":
        if status != "pending":
            raise NotPossible(f"Order {oid} is '{status}'. Its items can no longer be changed.")
        if set(args["item_ids"]) & set(args["new_item_ids"]):
            raise NotPossible("The new item must be different from the old one.")
        method = args["payment_method_id"]
        pairs, diff = _swap(order, args["item_ids"], args["new_item_ids"], products)
        swaps = "; ".join(f"{order['items'][i]['name']} → {_describe(v)}" for i, v in pairs)
        money = [_move(user, method, -diff)]
        order["payment_history"].append(
            _entry("payment" if diff > 0 else "refund", abs(diff), method))
        for i, v in pairs:
            order["items"][i] |= {"item_id": v["item_id"], "price": v["price"], "options": v["options"]}
        order["status"] = "pending (item modified)"
        return Plan(tool, f"Change order {oid}: {swaps}. {_money_text(diff)} This can be done only once.",
                    order, user, max(-diff, 0), money if diff else [],
                    {"order_id": oid, "items": swaps, "difference": _money_text(diff), "payment": _named(user, method)})
    if "pending" not in status:
        raise NotPossible(f"Order {oid} is '{status}'. It can no longer be changed.")
    if tool == "modify_pending_order_address":
        order["address"] = _address(args)
        return Plan(tool, f"Ship order {oid} to {_one_line(order['address'])}.", order, user,
                    facts={"order_id": oid, "new_address": _one_line(order["address"])})
    if tool == "modify_pending_order_payment":
        new, history = args["payment_method_id"], order["payment_history"]
        if len(history) != 1 or history[0]["transaction_type"] != "payment":
            raise NotPossible("The payment on this order was already changed.")
        old, total = history[0]["payment_method_id"], cents(history[0]["amount"])
        if new == old:
            raise NotPossible("The order is already paid with that method.")
        money = [_move(user, new, -total), _move(user, old, total)]
        history += [_entry("payment", total, new), _entry("refund", total, old)]
        return Plan(tool, f"Pay order {oid} ({usd(total)}) with your {_named(user, new)} instead of your {_named(user, old)}.",
                    order, user, 0, money,      # nothing leaves the shop overall
                    {"order_id": oid, "amount": usd(total), "from": _named(user, old), "to": _named(user, new)})
    raise NotPossible(f"Unknown action {tool}.")


def _address(args: dict) -> dict:
    return {k: args[k] for k in ("address1", "address2", "city", "state", "country", "zip")}


def _one_line(a: dict) -> str:
    return ", ".join(str(a[k]) for k in ("address1", "address2", "city", "state", "zip") if a[k])
