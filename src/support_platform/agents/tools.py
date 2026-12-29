"""What the agent can do. A tool is a function with a name and a description
that the model reads. The model only asks for a call: our code runs it."""
from __future__ import annotations

import json

from langchain.tools import tool

from ..knowledge import citations
from ..knowledge.search import Search
from ..shop.shop import WRITES, NotPossible
from ..shop.store import Store


class Desk:
    """Runs the tools of one chat, and writes down every call: for the page,
    and for the evaluation."""

    def __init__(self, store: Store, search: Search):
        self.store, self.search, self.log = store, search, []
        self.found: list[dict] = []                 # every article the search returned in this chat

    def call(self, name: str, /, **args) -> str:
        """Always returns text the model can read, also when it did not work."""
        if "order_id" in args:                      # models often drop the "#"
            args["order_id"] = "#" + args["order_id"].strip().lstrip("#")
        try:
            result = self.store.change(name, args) if name in WRITES else self._read(name, args)
        except NotPossible as e:
            result = f"NOT POSSIBLE: {e}"
        self.log.append({"tool": name, "args": args, "result": result})
        return result

    def _read(self, name: str, args: dict) -> str:
        if name == "find_customer":
            found = self.store.find_customer(**args)
            if not found:                           # say what to do next: an empty list makes the model give up
                raise NotPossible("Nobody fits all of these details. Try again with the full name and the zip code only.")
            return json.dumps(found)
        if name == "get_order_details":
            return json.dumps(self.store.order(args["order_id"]))
        if name == "get_product_details":
            return json.dumps(self.store.product(args["product_id"]))
        if name == "search_help":
            text = "\n\n".join(hit.cite() for hit in self.search.find(args["query"]))
            self.found += citations.articles(text)
            return text
        raise NotPossible(f"There is no tool {name}.")


def shop_tools(desk: Desk) -> dict:
    """Thin wrappers: the text a model reads, then straight to the desk."""

    @tool
    def search_help(query: str) -> str:
        """Search the shop's help articles."""
        return desk.call("search_help", query=query)

    @tool
    def find_customer(name: str, zip: str = "", email: str = "") -> str:
        """Find a customer by full name and zip code or email. Returns their user id, address, payment methods
        and order numbers."""
        return desk.call("find_customer", name=name, zip=zip, email=email)

    @tool
    def get_order_details(order_id: str) -> str:
        """Status, items, prices and payment of one order. order_id looks like '#W0000000'."""
        return desk.call("get_order_details", order_id=order_id)

    @tool
    def get_product_details(product_id: str) -> str:
        """All options of a product with item ids, prices and stock. A product id is not an item id."""
        return desk.call("get_product_details", product_id=product_id)

    @tool
    def cancel_pending_order(order_id: str, reason: str) -> str:
        """Cancel a pending order and refund it. reason: 'no longer needed' or 'ordered by mistake'."""
        return desk.call("cancel_pending_order", order_id=order_id, reason=reason)

    @tool
    def return_delivered_order_items(order_id: str, item_ids: list[str], payment_method_id: str, amount: float) -> str:
        """Return items from a delivered order. Works once per order, so list all items.
        amount: how much to refund, in dollars.
        payment_method_id: the id of the original one, or of a gift card on the account."""
        return desk.call("return_delivered_order_items", order_id=order_id, item_ids=item_ids,
                         payment_method_id=payment_method_id, amount=amount)

    return {t.name: t for t in (
        search_help,
        find_customer, get_order_details, get_product_details, cancel_pending_order, return_delivered_order_items,
    )}
