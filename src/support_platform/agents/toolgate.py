"""The only door to a tool. Agents hold a signed handoff and nothing else.

A read:   identity → off switch → policy → owner
A change: identity → off switch → plan from facts → policy → save
"""
from __future__ import annotations

import ast
import json
import logging
import operator

from ..core import keys
from ..core.clock import DAY, now
from ..core.journal import event
from ..core.ports import Conflict, Put, Table
from ..integrations.courier import Courier, CourierDown
from ..knowledge.search import Search
from ..security.gate import ACTIONS, PolicyGate, Ruling
from ..security.identity import Handoff, Identity, NotAllowed
from ..security.switches import is_off
from ..shop.shop import WRITES, NotPossible, Plan, plan

log = logging.getLogger(__name__)
LABELS = {
    "search_help": "Searching the help centre", "get_my_profile": "Looking up your account",
    "get_order_details": "Looking up your order", "get_product_details": "Checking the product",
    "find_products": "Looking for products", "track_parcel": "Asking the courier",
    "calculate": "Working out the total",
}


class ToolGate:
    def __init__(self, table: Table, identity: Identity, policy: PolicyGate, search: Search, courier: Courier):
        self.table, self.identity, self.policy = table, identity, policy
        self.search, self.courier = search, courier

    # ------------------------------------------------------------ the door
    def call(self, token: str, tool: str, args: dict) -> str:
        """Run one tool for one agent. Always returns text the agent can read;
        only a faked identity raises."""
        who = self.identity.open_handoff(token)
        self._still_ours(who)
        if "order_id" in args:                         # models often drop the "#"
            args = {**args, "order_id": "#" + str(args["order_id"]).strip().lstrip("#")}
        self._event(who, "step", LABELS.get(tool, "Preparing a change"), tool=tool, agent=who.agent)
        try:
            ruling = self._allowed(who, tool)
            if not ruling.allowed:
                return self._refuse(who, tool, args, ruling)
            result = self._change(who, tool, args) if tool in WRITES else self._read(who, tool, args)
        except NotPossible as e:
            result = f"NOT POSSIBLE: {e}"
        self._event(who, "tool_result", tool, tool=tool, args=args, agent=who.agent, result=result)
        return result

    def _event(self, who: Handoff, kind: str, text: str, **data) -> None:
        self.table.write(event(who.tenant, who.run_id, kind, text, **data))

    def _still_ours(self, who: Handoff) -> None:
        run = self.table.get(keys.run(who.tenant, who.run_id), "RUN")
        if not run or run["user_id"] != who.user_id:
            raise NotAllowed("this run belongs to someone else")

    def _allowed(self, who: Handoff, tool: str, **context) -> Ruling:
        if tool not in ACTIONS:
            return Ruling(False, "unknown-tool", f"There is no tool called {tool}.")
        return self.policy.decide(agent=who.agent, tool=tool, tenant=who.tenant, user=who.user_id,
                                  agent_disabled=is_off(self.table, who.tenant, who.agent), **context)

    def _refuse(self, who: Handoff, tool: str, args: dict, ruling: Ruling) -> str:
        self._event(who, "denied", ruling.reason, tool=tool, rule=ruling.rule)
        return f"DENIED: {ruling.reason} Do not try another way."

    # ------------------------------------------------------------ reading
    def _get(self, who: Handoff, sk: str) -> dict | None:
        return self.table.get(keys.shop(who.tenant), sk)


    def _order(self, who: Handoff, tool: str, order_id: str) -> dict:
        """An order, but only for its owner. Someone else's order looks the
        same as one that does not exist, so nothing leaks."""
        order = self._get(who, f"ORDER#{order_id}")
        if order is None:
            raise NotPossible(f"Order {order_id} was not found on this account.")
        ruling = self._allowed(who, tool, owner=order["user_id"])
        if not ruling.allowed:
            self._refuse(who, tool, {"order_id": order_id}, ruling)
            raise NotPossible(f"Order {order_id} was not found on this account.")
        return order

    def _read(self, who: Handoff, tool: str, args: dict) -> str:
        if tool == "get_my_profile":
            return _shown(self._get(who, f"USER#{who.user_id}"))
        if tool == "get_order_details":
            return _shown(self._order(who, tool, args["order_id"]))
        if tool == "get_product_details":
            found = self._get(who, f"PRODUCT#{args['product_id']}")
            if not found:
                raise NotPossible("Product not found.")
            return _shown(found)
        if tool == "find_products":
            words = args["name"].lower().split()
            found = [{"name": p["name"], "product_id": p["product_id"]}
                     for p in self.table.query(keys.shop(who.tenant), "PRODUCT#")
                     if any(w.rstrip("s") in p["name"].lower() for w in words)]
            return json.dumps(found[:10])
        if tool == "calculate":
            return calculate(args["expression"])
        if tool == "track_parcel":
            return self._track(who, self._order(who, tool, args["order_id"]))
        if tool == "search_help":
            hits = self.search.find(who.tenant, args["query"])
            return "\n\n".join(h.cite() for h in hits)
        raise NotPossible(f"{tool} cannot be used here.")

    def _track(self, who: Handoff, order: dict) -> str:
        """The order is already checked to be this customer's. The courier gets
        the tracking number and nothing else."""
        numbers = [n for f in order.get("fulfillments", []) for n in f["tracking_id"]]
        if not numbers:
            raise NotPossible(f"Order {order['order_id']} is '{order['status']}' and has no parcel yet.")
        try:
            text = "\n\n".join(self.courier.track(n) for n in numbers)
        except CourierDown as e:
            raise NotPossible("Parcel tracking is not available right now. "
                              f"In our own records, order {order['order_id']} is '{order['status']}'.") from e
        return text


    # ------------------------------------------------------------ changing
    def _change(self, who: Handoff, tool: str, args: dict) -> str:
        p, order = self._plan(who, tool, args)
        ruling = self._allowed(who, tool, **self._facts(who, order, p))
        if not ruling.allowed:
            return self._refuse(who, tool, args, ruling)
        return self.commit(tool, args, tenant=who.tenant, user_id=who.user_id, agent=who.agent,
                           chain=who.conversation_id)

    def _plan(self, who: Handoff, tool: str, args: dict) -> tuple[Plan, dict | None]:
        order = self._order(who, tool, args["order_id"]) if "order_id" in args else None
        return self._work_out(who.tenant, who.user_id, tool, args, order), order

    def _work_out(self, tenant: str, user_id: str, tool: str, args: dict, order: dict | None) -> Plan:
        user = self.table.get(keys.shop(tenant), f"USER#{user_id}")
        ids = {i["product_id"] for i in (order or {}).get("items", [])}
        products = {i: self.table.get(keys.shop(tenant), f"PRODUCT#{i}") for i in ids}
        return plan(tool, args, order=order, user=user, products=products)

    def _facts(self, who: Handoff, order: dict | None, p: Plan) -> dict:
        """What the policy is told. All of it comes from the database."""
        return {"owner": order["user_id"] if order else who.user_id,
                "refund_cents": p.refund_cents,
                "refunded_today_cents": self._refunded_today(who.tenant, who.user_id)[1],
                "days_since_delivery": _days_since_delivery(order)}

    def _refunded_today(self, tenant: str, user_id: str) -> tuple[dict, int]:
        pk = keys.user(tenant, user_id)
        item = self.table.get(pk, "REFUNDS24H") or {"pk": pk, "sk": "REFUNDS24H", "list": []}
        item["list"] = [r for r in item["list"] if r["at"] > now() - DAY]
        return item, sum(r["cents"] for r in item["list"])


    def commit(self, tool: str, args: dict, *, tenant: str, user_id: str, agent: str, chain: str) -> str:
        """Save the change. Works from fresh data every time: if anything moved
        since we read it, the database refuses, and we start again."""
        for _ in range(6):
            order = self.table.get(keys.shop(tenant), f"ORDER#{args['order_id']}") if "order_id" in args else None
            user_before = self.table.get(keys.shop(tenant), f"USER#{user_id}")
            p = self._work_out(tenant, user_id, tool, args, order)
            today, refunded = self._refunded_today(tenant, user_id)
            ruling = self.policy.decide(
                agent=agent, tool=tool, tenant=tenant, user=user_id, agent_disabled=is_off(self.table, tenant, agent),
                owner=order["user_id"] if order else user_id, refund_cents=p.refund_cents,
                refunded_today_cents=refunded, days_since_delivery=_days_since_delivery(order))
            if not ruling.allowed:
                raise NotPossible(ruling.reason)
            result = f"DONE: {p.summary}"
            ops = []
            if p.order:
                ops.append(Put(p.order))
            if p.user != user_before:
                ops.append(Put(p.user))
            refund = None
            if p.money:
                refund = self._refund(tenant, user_id, chain, tool, p)
                ops.append(Put(refund))
                if p.refund_cents:
                    today["list"].append({"at": now(), "cents": p.refund_cents})
                    ops.append(Put(today))
            try:
                self.table.write(*ops)
            except Conflict:
                continue
            return result
        raise NotPossible("The order changed in the meantime. Please try again.")

    def _refund(self, tenant: str, user_id: str, chain: str, tool: str, p: Plan) -> dict:
        """The refund record. Until we have a worker, somebody pays it by hand."""
        refund_id, waiting = keys.new_id("rf"), any(not m["done"] for m in p.money)
        return {"pk": keys.shop(tenant), "sk": f"REFUND#{refund_id}", "id": refund_id,
                "user_id": user_id, "conversation_id": chain, "tool": tool,
                "order_id": (p.order or {}).get("order_id"), "cents": p.refund_cents,
                "money": p.money, "status": "pending" if waiting else "paid", "at": now()}


# ---------------------------------------------------------------- small helpers
def _shown(item: dict) -> str:
    """Everything we know, without our own database keys."""
    return json.dumps({k: v for k, v in item.items() if k not in ("pk", "sk", "v")})


def _days_since_delivery(order: dict | None) -> int | None:
    return int((now() - order["delivered_at"]) // DAY) if order and "delivered_at" in order else None


_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
        ast.Div: operator.truediv, ast.USub: operator.neg}


def calculate(expression: str) -> str:
    """Plus, minus, times, divide. Never `eval`: this text comes from a model."""
    def go(n):
        if isinstance(n, ast.Constant) and isinstance(n.value, (int, float)):
            return n.value
        if isinstance(n, ast.BinOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](go(n.left), go(n.right))
        if isinstance(n, ast.UnaryOp) and type(n.op) in _OPS:
            return _OPS[type(n.op)](go(n.operand))
        raise ValueError
    try:
        return f"{go(ast.parse(expression, mode='eval').body):.2f}"
    except (ValueError, SyntaxError, ZeroDivisionError, RecursionError) as e:
        raise NotPossible("Only + - * / and numbers work here.") from e
