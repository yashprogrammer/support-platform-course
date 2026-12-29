"""The AI works with labels. Only our code knows the values behind them.

    the database      Visa ending 9212, 12 Oak Lane, Denver, CO, 80279
    the AI sees       [credit card 1],  [saved address] in Denver
    the customer      sees the real values again

Three steps, one small function each:

  view()     what a tool may show. Hidden by default: a field that is not on
             the list below never reaches the AI, also when it is added later.
  resolve()  the AI sends a label back, our code puts in the real value
  hide()     a second net: replaces known private values in any other text
  reveal()   the reply on its way to the customer gets the real values
"""
from __future__ import annotations

import json
import re

from ..core import keys
from ..core.clock import DAY, now
from ..core.ports import Table
from ..shop.shop import NotPossible, _named, _one_line

ADDRESS = ("address1", "address2", "city", "state", "country", "zip")
SAVED = "[saved address]"
LABEL = re.compile(r"\[(?:saved address|(?:address|tracking number) of order #W\d+|(?:credit card|gift card|paypal) \d+)\]", re.I)
# The AI likes to write "[saved address], Suite 77" for a changed address.
UNIT = r"(?:suite|ste\.?|apartment|apt\.?|unit|floor|room)\s+#?\w+"
JOIN = r"(?:\s|,|\(|but|with|and|at|in|to|now|changed|updated)*"
WITH_UNIT = re.compile(rf"(?P<label>{LABEL.pattern}){JOIN}\b(?P<after>{UNIT})\)?|"
                       rf"\b(?P<before>{UNIT})(?:\s|,|at|of|in|on)*(?P<label2>{LABEL.pattern})", re.I)

# The only fields the AI may see as they are.
ORDER = ("order_id", "status", "items", "cancel_reason", "return_items", "exchange_items",
         "exchange_new_items", "exchange_price_difference")
ITEM = ("name", "product_id", "item_id", "price", "options")
PRODUCT = ("name", "product_id", "variants")


def _pick(item: dict, fields: tuple) -> dict:
    return {k: item[k] for k in fields if k in item}


class Vault:
    """One customer's private values and the labels that stand for them."""

    def __init__(self, user: dict, orders: list[dict]):
        self.user = user
        self.methods, count = {}, {}
        for method in sorted(user["payment_methods"]):
            kind = user["payment_methods"][method]["source"].replace("_", " ")
            count[kind] = count.get(kind, 0) + 1
            self.methods[f"[{kind} {count[kind]}]"] = method
        self.addresses = {SAVED: user["address"]} | {
            f"[address of order {o['order_id']}]": o["address"] for o in orders}
        self.parcels = {f"[tracking number of order {o['order_id']}]": parcels(o) for o in orders if parcels(o)}

    @classmethod
    def open(cls, table: Table, tenant: str, user_id: str) -> Vault:
        user = table.get(keys.shop(tenant), f"USER#{user_id}")
        orders = [table.get(keys.shop(tenant), f"ORDER#{o}") for o in user["orders"]]
        return cls(user, [o for o in orders if o])

    @classmethod
    def empty(cls) -> Vault:
        """When the shop's data cannot be read: nothing to hide or to reveal."""
        vault = object.__new__(cls)
        vault.user, vault.methods, vault.addresses, vault.parcels = None, {}, {}, {}
        return vault

    def label(self, method: str) -> str:
        return next((k for k, v in self.methods.items() if v == method), "[unknown payment method]")

    # ------------------------------------------------------------ to the AI
    def profile(self) -> str:
        methods = []
        for label, method in self.methods.items():
            m = self.user["payment_methods"][method]
            methods.append({"label": label, **_pick(m, ("brand", "balance"))})
        return json.dumps({"payment_methods": methods, "orders": self.user["orders"],
                           "address": {"label": SAVED, "city": self.user["address"]["city"]}})

    def order(self, order: dict) -> str:
        out = _pick(order, ORDER) | {"items": [_pick(i, ITEM) for i in order["items"]]}
        out["payment_history"] = [{**_pick(p, ("transaction_type", "amount")),
                                   "payment_method_id": self.label(p["payment_method_id"])}
                                  for p in order["payment_history"]]
        for k in ("return_payment_method_id", "exchange_payment_method_id"):
            if k in order:
                out[k] = self.label(order[k])
        for k in ("placed_at", "delivered_at"):
            if k in order:
                out[k] = f"{int((now() - order[k]) // DAY)} days ago"
        out["address"] = {"label": f"[address of order {order['order_id']}]", "city": order["address"]["city"],
                          "same_as_saved_address": order["address"] == self.user["address"]}
        if parcels(order):
            out["tracking_number"] = f"[tracking number of order {order['order_id']}]"
        return json.dumps(out)

    def hide(self, text: str) -> str:
        """For text that is not a record, such as "Refund $20 to your Visa ending 9212"."""
        for value, label in self._values():
            text = re.sub(rf"(?<!\w){re.escape(value)}(?!\w)", lambda _, to=label: to, text, flags=re.I)
        return text

    def _values(self) -> list[tuple[str, str]]:
        if not self.user:
            return []
        name = self.user["name"]
        pairs = [(self.user["email"], "[email]"), (f"{name['first_name']} {name['last_name']}", "[customer name]"),
                 (self.user["user_id"], "[customer]")]
        for label, method in self.methods.items():
            pairs.append((method, label))
            if self.user["payment_methods"][method]["source"] == "credit_card":
                pairs.append((_named(self.user, method), label))
        for label, a in self.addresses.items():
            pairs += [(_one_line(a), label), (a["address1"], label), (a["zip"], label)]
        pairs += [(number, label) for label, numbers in self.parcels.items() for number in numbers]
        return sorted(((v, k) for v, k in pairs if v), key=lambda x: -len(x[0]))      # longest first

    # ------------------------------------------------------------ from the AI
    def resolve(self, args: dict) -> dict:
        """Labels become values. What the customer typed stays as it is."""
        args = dict(args)
        if "payment_method_id" in args:
            args["payment_method_id"] = self._method(str(args["payment_method_id"]))
        if "address1" in args:
            label = args.pop("use_address", "") or (args["address1"] if "address of order" in args["address1"]
                                                    or "saved address" in args["address1"] else "")
            if label:
                address = next((a for k, a in self.addresses.items() if _same(k, label)), None)
                if address is None:
                    raise NotPossible(f"There is no address called {label} on this account.")
                typed = {k: args[k] for k in ADDRESS if args.get(k) and not LABEL.search(str(args[k]))}
                args |= address | typed                # "the same address, but Suite 641"
            if missing := [k for k in ("address1", "city", "state", "zip") if not args.get(k)]:
                raise NotPossible(f"The address is not complete. Missing: {', '.join(missing)}.")
            args["country"] = args.get("country") or "USA"
        return args

    def _method(self, said: str) -> str:
        """A label, or how the customer wrote it: "Visa ending 9212"."""
        for label, method in self.methods.items():
            if _same(label, said):
                return method
        four = re.search(r"(?<!\d)(\d{4})\W*$", said)
        found = [m for m, v in self.user["payment_methods"].items() if four and v.get("last_four") == four[1]]
        return found[0] if len(found) == 1 else said

    # ------------------------------------------------------------ to the customer
    def reveal(self, text: str) -> str:
        def value(m: re.Match) -> str:
            for label, method in self.methods.items():
                if _same(label, m[0]):
                    return _named(self.user, method)
            for label, address in self.addresses.items():
                if _same(label, m[0]):
                    return _one_line(address)
            for label, numbers in self.parcels.items():
                if _same(label, m[0]):
                    return ", ".join(numbers)
            return m[0].strip("[]")

        def one_address(m: re.Match) -> str:
            """The label and the unit next to it are one address, not two."""
            label, unit = m["label"] or m["label2"], m["after"] or m["before"]
            address = next((a for k, a in self.addresses.items() if _same(k, label)), None)
            return _one_line({**address, "address2": unit}) if address else m[0]
        return LABEL.sub(value, WITH_UNIT.sub(one_address, text))


def _same(a: str, b: str) -> bool:
    return a.strip("[] ").lower() == b.strip("[] ").lower()


def parcels(order: dict) -> list[str]:
    """The tracking numbers of an order. An order that was not sent yet has none."""
    return [n for f in order.get("fulfillments", []) for n in f["tracking_id"]]


def product(p: dict) -> str:
    return json.dumps(_pick(p, PRODUCT))


def private_values(user: dict, orders: list[dict]) -> set[str]:
    """Everything that must never reach the AI. The evaluation looks for these."""
    cards = [m["last_four"] for m in user["payment_methods"].values() if "last_four" in m]
    out = {user["email"], user["user_id"], f"{user['name']['first_name']} {user['name']['last_name']}",
           *user["payment_methods"], *(f"ending {c}" for c in cards), *(f'"{c}"' for c in cards)}
    for a in (user["address"], *(o["address"] for o in orders)):
        out |= {a["address1"], a["zip"]}
    out |= {n for o in orders for n in parcels(o)}
    return {v.lower() for v in out}
