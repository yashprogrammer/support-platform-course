"""A fresh shop for every test. Loading the data once and copying the file
keeps the suite fast."""
import shutil

import pytest
from fastapi.testclient import TestClient

from support_platform.app.api import create_app
from support_platform.app.platform import build
from support_platform.core import clock
from support_platform.core.config import Settings
from support_platform.security.identity import Handoff, Principal
from support_platform.shop.seed import DEMO_CUSTOMER, load

URBAN, EVERYDAY = "urban-nest", "everyday-store"


@pytest.fixture(scope="session")
def seeded(tmp_path_factory):
    path = tmp_path_factory.mktemp("seed") / "shop.sqlite"
    p = build(Settings(sqlite_path=str(path)))
    load(p.storage.table, p.search)
    p.storage.table.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return path


class NoWorker:
    """The agents still run inside the request, so nothing is ever left to do."""
    drain = staticmethod(lambda: None)


class Shop:
    """The platform plus the few helpers every test needs."""

    def __init__(self, path, **settings):
        kw = {k: settings.pop(k) for k in ("model_factory", "checks") if k in settings}
        self.p = build(Settings(sqlite_path=str(path), **settings), **kw)
        self.table, self.worker = self.p.storage.table, NoWorker()

    def user(self, tenant=URBAN, user_id=DEMO_CUSTOMER):
        return self.table.get(f"T#{tenant}", f"USER#{user_id}")

    def order(self, order_id, tenant=URBAN):
        return self.table.get(f"T#{tenant}", f"ORDER#{order_id}")

    def orders(self, tenant=URBAN, user_id=DEMO_CUSTOMER):
        """The customer's orders, cheapest first."""
        got = [self.order(o, tenant) for o in self.user(tenant, user_id)["orders"]]
        return sorted(got, key=lambda o: sum(i["price"] for i in o["items"]))

    def ask(self, text, tenant=URBAN, user_id=DEMO_CUSTOMER, conversation=None):
        """Send a message and let the agents answer. Returns the run."""
        run = self.p.runs.start(tenant, user_id, text, conversation)
        self.p.engine.work(tenant, run["id"])
        return self.p.runs.get(tenant, run["id"])

    def answer(self, run, yes=True, text=""):
        self.p.runs.answer(self.p.runs.get(run["tenant"], run["id"]), yes, text)
        self.p.engine.work(run["tenant"], run["id"])
        return self.p.runs.get(run["tenant"], run["id"])

    def conversation(self, run):
        return self.p.runs.conversation(run["tenant"], run["user_id"], run["conversation_id"])

    def chat(self, run):
        return [m["text"] for m in self.table.query(f"T#{run['tenant']}#C#{run['conversation_id']}", "MSG#")]

    def events(self, run, kind=None):
        return [e for e in self.table.query(f"T#{run['tenant']}#R#{run['id']}", "EV#") if kind in (None, e["kind"])]

    def refunds(self, tenant=URBAN):
        return self.table.query(f"T#{tenant}", "REFUND#")

    def approvals(self, tenant=URBAN):
        return self.table.query(f"T#{tenant}", "APPROVAL#")


    def acting(self, agent="refund_agent", tenant=URBAN, user_id=DEMO_CUSTOMER, text="test"):
        """A signed handoff for calling the tool gate without any model."""
        run = self.p.runs.start(tenant, user_id, text)
        return self.p.identity.sign_handoff(Handoff(
            tenant, user_id, agent, run["id"], run["conversation_id"])), run

    def call(self, token, tool, yes=True, **args):
        return self.p.gate.call(token, tool, args, confirm=lambda q: {"yes": yes, "plan": q["plan"]})

    staff = staticmethod(lambda name="amy", role="approver", tenant=URBAN: Principal(tenant, name, role))


@pytest.fixture
def make_shop(seeded, tmp_path):
    def make(name="shop", **settings):
        path = tmp_path / f"{name}.sqlite"
        if not path.exists():
            shutil.copy(seeded, path)
        return Shop(path, **settings)
    yield make
    clock.reset()


@pytest.fixture
def shop(make_shop):
    return make_shop()


@pytest.fixture
def api(shop):
    with TestClient(create_app(shop.p)) as client:
        client.shop = shop
        yield client
