"""The shop's customers, orders and products, read from a file.

Changes stay in memory: they are gone when the program stops, and only this
program sees them. A database comes in 06 API and login.
"""
from __future__ import annotations

import json
from functools import cache
from uuid import uuid4

from ..core.config import ROOT
from .shop import NotPossible, plan


def new_id(kind: str) -> str:
    return f"{kind}_{uuid4().hex[:12]}"


@cache
def _file() -> dict:
    return json.loads((ROOT / "data" / "tau2" / "db.json").read_text())


class Store:
    def __init__(self):
        self.users, self.orders, self.products = (dict(_file()[k]) for k in ("users", "orders", "products"))

    def find_customer(self, name: str, zip: str = "", email: str = "") -> list[dict]:
        """Everyone with this name, and with this zip code and email if they are given."""
        def fits(u: dict) -> bool:
            full = f"{u['name']['first_name']} {u['name']['last_name']}"
            return (name.strip().lower() == full.lower() and zip in ("", u["address"]["zip"])
                    and email.lower() in ("", u["email"].lower()))
        return [u for u in self.users.values() if fits(u)]

    def order(self, order_id: str) -> dict:
        if order_id not in self.orders:
            raise NotPossible(f"Order {order_id} was not found.")
        return self.orders[order_id]

    def product(self, product_id: str) -> dict:
        if product_id not in self.products:
            raise NotPossible("Product not found.")
        return self.products[product_id]

    def change(self, tool: str, args: dict) -> str:
        """Work out the change with the shop's rules, then save it."""
        order = self.order(args["order_id"]) if "order_id" in args else None
        user = self.users.get(order["user_id"] if order else args["user_id"])
        if user is None:
            raise NotPossible("Customer not found.")
        done = plan(tool, args, order=order, user=user, products=self.products)
        if done.order:
            self.orders[done.order["order_id"]] = done.order
        self.users[done.user["user_id"]] = done.user
        return f"DONE: {done.summary}"
