"""Load both shops into an empty database.

τ²-bench has no dates and one shop, so we add:
  * `placed_at` and `delivered_at` for every order,
  * a second shop with 40 of the same customers. Its order numbers also exist
    in the first shop but belong to other people, which makes any tenant leak
    show up in tests at once.
"""
from __future__ import annotations

import hashlib
import json

from ..core import keys
from ..core.clock import DAY, now
from ..core.config import ROOT
from ..core.ports import Put, Table
from ..knowledge.documents import adopt
from ..knowledge.search import Search

DEMO_CUSTOMER = "chen_silva_7485"
STAFF = {"amy": "approver", "sam": "senior_approver", "ada": "admin"}
PLATFORM = {"pia": "platform_admin"}            # works for the platform, not for one shop
# Days since delivery for the demo customer at Urban Nest, by order size.
DEMO_DAYS = {46.0: 5, 241.06: 10, 1635.75: 12, 4293.43: 45}


def _days(order_id: str) -> int:
    return int(hashlib.sha256(order_id.encode()).hexdigest(), 16) % 60


def order_item(tenant: str, order: dict, days: int | None = None) -> dict:
    days = _days(order["order_id"]) if days is None else days
    item = {"pk": keys.shop(tenant), "sk": f"ORDER#{order['order_id']}", **order,
            "placed_at": now() - (days + 6) * DAY}
    if order["status"] == "delivered":
        item["delivered_at"] = now() - days * DAY
    return item


def second_shop(db: dict) -> tuple[list[dict], list[tuple[dict, int | None]]]:
    ids = sorted(db["users"])
    chosen = {DEMO_CUSTOMER, "fatima_anderson_7445", "isabella_brown_3584", *ids[::14]}
    users = [db["users"][u] for u in sorted(chosen)][:40]
    order_ids = sorted(o for u in users for o in u["orders"])
    renamed = dict(zip(order_ids, order_ids[7:] + order_ids[:7], strict=True))
    users = [{**u, "orders": [renamed[o] for o in u["orders"]]} for u in users]
    orders = []
    for old, new in renamed.items():
        order = {**db["orders"][old], "order_id": new}
        total = round(sum(i["price"] for i in order["items"]), 2)
        demo = DEMO_DAYS.get(total) if order["user_id"] == DEMO_CUSTOMER else None
        orders.append((order, demo))
    return users, orders


def load(table: Table, search: Search | None = None, tenants=("everyday-store", "urban-nest")) -> dict:
    db = json.loads((ROOT / "data" / "tau2" / "db.json").read_text())
    second = second_shop(db)
    shops = {"everyday-store": (db["users"].values(), [(o, None) for o in db["orders"].values()]),
             "urban-nest": second}
    shops["evaluation"] = shops["everyday-store"]        # loaded only by scripts/evaluate_live.py
    counts = {}
    for tenant in tenants:
        users, orders = shops[tenant]
        items = [{"pk": keys.shop(tenant), "sk": f"USER#{u['user_id']}", **u} for u in users]
        items += [order_item(tenant, o, days) for o, days in orders]
        items += [{"pk": keys.shop(tenant), "sk": f"PRODUCT#{p['product_id']}", **p}
                  for p in db["products"].values()]
        for i in range(0, len(items), 50):
            table.write(*(Put(x, force=True) for x in items[i:i + 50]))
        counts[tenant] = len(items)
        if search:
            adopt(table, search, tenant)
    return counts
