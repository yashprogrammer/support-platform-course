"""What the agent can do. A tool is a function with a name and a description
that the model reads. The model only asks for a call: our code runs it."""
from __future__ import annotations

import ast
import json
import operator

from langchain.tools import tool

from ..integrations.courier import Courier, CourierDown
from ..knowledge import citations
from ..knowledge.search import Search
from ..shop.shop import WRITES, NotPossible
from ..shop.store import Store


class Desk:
    """Runs the tools of one chat, and writes down every call: for the page,
    and for the evaluation."""

    def __init__(self, store: Store, search: Search, courier: Courier):
        self.store, self.search, self.courier, self.log = store, search, courier, []
        self.found: list[dict] = []                 # every article the search returned in this chat
        self.tokens = 0                             # used by the specialists

    def take_tokens(self) -> int:
        used, self.tokens = self.tokens, 0
        return used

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
        if name == "find_products":
            words = args["name"].lower().split()
            return json.dumps([{"name": p["name"], "product_id": p["product_id"]} for p in self.store.products.values()
                               if any(w.rstrip("s") in p["name"].lower() for w in words)][:10])
        if name == "calculate":
            return calculate(args["expression"])
        if name == "track_parcel":
            return self._track(self.store.order(args["order_id"]))
        raise NotPossible(f"There is no tool {name}.")

    def _track(self, order: dict) -> str:
        """The courier gets the tracking number and nothing else."""
        numbers = [n for f in order.get("fulfillments", []) for n in f["tracking_id"]]
        if not numbers:
            raise NotPossible(f"Order {order['order_id']} is '{order['status']}' and has no parcel yet.")
        try:
            return "\n\n".join(self.courier.track(n) for n in numbers)
        except CourierDown as e:
            raise NotPossible("Parcel tracking is not available right now. "
                              f"In our own records, order {order['order_id']} is '{order['status']}'.") from e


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
    def find_products(name: str) -> str:
        """Find product ids by product name, such as 'desk lamp'."""
        return desk.call("find_products", name=name)

    @tool
    def get_product_details(product_id: str) -> str:
        """All options of a product with item ids, prices and stock. A product id is not an item id."""
        return desk.call("get_product_details", product_id=product_id)

    @tool
    def track_parcel(order_id: str) -> str:
        """Where the parcel of a shipped order is, and the driver's note, from the courier company."""
        return desk.call("track_parcel", order_id=order_id)

    @tool
    def calculate(expression: str) -> str:
        """Add, subtract, multiply or divide numbers, such as '12.50 + 3 * 4'."""
        return desk.call("calculate", expression=expression)

    @tool
    def modify_pending_order_items(order_id: str, item_ids: list[str], new_item_ids: list[str],
                                   payment_method_id: str) -> str:
        """Swap items in a pending order for other options of the same product. Works once per order.
        new_item_ids[i] replaces item_ids[i]. payment_method_id pays or receives the difference:
        its id, such as gift_card_0000000."""
        return desk.call("modify_pending_order_items", order_id=order_id, item_ids=item_ids,
                         new_item_ids=new_item_ids, payment_method_id=payment_method_id)

    @tool
    def modify_pending_order_payment(order_id: str, payment_method_id: str) -> str:
        """Pay a pending order with another payment method on the account.
        payment_method_id: its id, such as credit_card_0000000."""
        return desk.call("modify_pending_order_payment", order_id=order_id, payment_method_id=payment_method_id)

    @tool
    def modify_pending_order_address(order_id: str, address1: str, city: str, state: str, country: str, zip: str,
                                     address2: str = "") -> str:
        """Change where a pending order is delivered. state is like 'CA', country 'USA', address2 may be empty."""
        return desk.call("modify_pending_order_address", order_id=order_id, address1=address1, address2=address2,
                         city=city, state=state, country=country, zip=zip)

    @tool
    def modify_user_address(user_id: str, address1: str, city: str, state: str, country: str, zip: str,
                            address2: str = "") -> str:
        """Change the customer's default address. Orders already placed keep theirs.
        state is like 'CA', country 'USA', address2 may be empty."""
        return desk.call("modify_user_address", user_id=user_id, address1=address1, address2=address2,
                         city=city, state=state, country=country, zip=zip)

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

    @tool
    def exchange_delivered_order_items(order_id: str, item_ids: list[str], new_item_ids: list[str],
                                       payment_method_id: str) -> str:
        """Exchange delivered items for other options of the same product. Works once per order.
        new_item_ids[i] replaces item_ids[i]. payment_method_id pays or receives the difference:
        its id, such as gift_card_0000000."""
        return desk.call("exchange_delivered_order_items", order_id=order_id, item_ids=item_ids,
                         new_item_ids=new_item_ids, payment_method_id=payment_method_id)

    return {t.name: t for t in (
        search_help,
        find_products, track_parcel, calculate, modify_pending_order_items, modify_pending_order_payment,
        modify_pending_order_address, modify_user_address, exchange_delivered_order_items,
        find_customer, get_order_details, get_product_details, cancel_pending_order, return_delivered_order_items,
    )}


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
