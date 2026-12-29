"""One set of rules, two databases. The laptop (SQLite) and AWS (DynamoDB and
SQS, simulated by moto) must behave the same, or the swap is not safe."""
import threading

import pytest
from moto import mock_aws

from support_platform.adapters import open_storage
from support_platform.adapters.aws import create_resources
from support_platform.app.platform import build
from support_platform.app.worker import Worker
from support_platform.core import clock
from support_platform.core.config import Settings
from support_platform.core.ports import Check, Conflict, Delete, Put
from support_platform.security.identity import Principal
from support_platform.shop.seed import DEMO_CUSTOMER, load


@pytest.fixture(params=["sqlite", "aws"])
def storage(request, tmp_path, monkeypatch):
    cfg = Settings(store=request.param, sqlite_path=str(tmp_path / "x.sqlite"), visibility_seconds=1)
    if request.param == "sqlite":
        yield open_storage(cfg)
    else:
        for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
            monkeypatch.setenv(k, "testing")
        with mock_aws():
            create_resources(cfg)
            yield open_storage(cfg)
    clock.reset()


def test_values_come_back_unchanged(storage):
    item = {"pk": "a", "sk": "1", "price": 46.5, "n": 3, "ok": True, "deep": {"list": [1, 2.25, "x", None]}}
    storage.table.write(Put(dict(item)))
    got = storage.table.get("a", "1")
    assert got.pop("v") == 1 and got == item
    assert storage.table.get("a", "none") is None


def test_a_stale_write_is_refused(storage):
    t = storage.table
    t.write(Put({"pk": "a", "sk": "1", "n": 0}))
    first, second = t.get("a", "1"), t.get("a", "1")
    t.write(Put({**first, "n": 1}))
    with pytest.raises(Conflict):
        t.write(Put({**second, "n": 2}))
    with pytest.raises(Conflict):
        t.write(Put({"pk": "a", "sk": "1", "n": 9}))          # "new" but already there
    assert t.get("a", "1")["n"] == 1


def test_all_or_nothing(storage):
    t = storage.table
    t.write(Put({"pk": "run", "sk": "RUN", "epoch": 2}))
    with pytest.raises(Conflict):
        t.write(Put({"pk": "a", "sk": "1"}), Check("run", "RUN", {"epoch": 1}))
    assert t.get("a", "1") is None
    t.write(Put({"pk": "a", "sk": "1"}), Check("run", "RUN", {"epoch": 2}))
    t.write(Delete("a", "1"), Put({"pk": "a", "sk": "2"}))
    assert [i["sk"] for i in t.query("a")] == ["2"]


def test_query_by_prefix_in_order(storage):
    t = storage.table
    t.write(*(Put({"pk": "a", "sk": s}) for s in ("X#2", "X#1", "Y#1", "X#3")))
    assert [i["sk"] for i in t.query("a", "X#")] == ["X#1", "X#2", "X#3"]
    assert [i["sk"] for i in t.query("a", "X#", 2, newest_first=True)] == ["X#3", "X#2"]


def test_due_items(storage):
    t = storage.table
    t.write(Put({"pk": "a", "sk": "1", "gpk": "wait", "gsk": clock.stamp(10)}),
            Put({"pk": "a", "sk": "2", "gpk": "wait", "gsk": clock.stamp(20)}), Put({"pk": "a", "sk": "3"}))
    assert [i["sk"] for i in t.due("wait", clock.stamp(15))] == ["1"]


def test_a_counter_never_passes_its_ceiling(storage):
    t = storage.table
    assert t.increment("a", "c", "used", 60, ceiling=100)
    assert not t.increment("a", "c", "used", 41, ceiling=100)
    assert t.increment("a", "c", "used", 40, ceiling=100)
    assert t.increment("a", "c", "used", -100) and t.get("a", "c")["used"] == 0


def test_queue_redelivers_then_gives_up(storage):
    import time
    q = storage.queue
    q.send("payments", {"n": 1})
    q.send("payments", {"n": 2})
    m = q.receive("payments")
    q.ack(m)
    other = 3 - m.body["n"]
    for i in range(1, 6):                                   # never acknowledged
        got = q.receive("payments")
        assert (got.body["n"], got.receives) == (other, i)
        assert q.receive("payments") is None                # hidden while someone works on it
        time.sleep(1.05)
    assert q.receive("payments") is None
    assert q.dead("payments") == [{"n": other}] and q.depth("payments") == 0


class LittleShop:
    """Loads one customer instead of a whole shop: moto copies the table for every write, so size costs minutes."""

    def __init__(self, table):
        self.table = table

    def write(self, *ops):
        keep = [o for o in ops if not (o.item["sk"].startswith(("USER#", "ORDER#")) and o.item["user_id"] != DEMO_CUSTOMER)
                and not o.item["sk"].startswith("PRODUCT#")]
        if keep:
            self.table.write(*keep)

    def __getattr__(self, name):
        return getattr(self.table, name)


def test_the_whole_refund_works_on_simulated_aws(monkeypatch):
    """Same business code, AWS adapters: refund, approval, payment, saved steps."""
    for k in ("AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY"):
        monkeypatch.setenv(k, "testing")
    with mock_aws():
        cfg = Settings(store="aws")
        create_resources(cfg)
        p = build(cfg)
        w, t = Worker(p), p.storage.table
        load(LittleShop(t), tenants=("urban-nest",))

        def order(total):
            return next(o for o in t.query("T#urban-nest", "ORDER#") if o["user_id"] == DEMO_CUSTOMER
                        and round(sum(i["price"] for i in o["items"]), 2) == total)["order_id"]

        def refund(order_id):
            run = p.runs.start("urban-nest", DEMO_CUSTOMER, f"I want to return order {order_id}")
            w.drain()
            p.runs.answer(p.runs.get("urban-nest", run["id"]), True)
            w.drain()
            return p.runs.get("urban-nest", run["id"])

        assert refund(order(46.0))["reply"].startswith("All done")
        assert refund(order(1635.75))["outcome"] == "waiting"
        a = t.query("T#urban-nest", "APPROVAL#")[0]
        p.approvals.decide(Principal("urban-nest", "amy", "approver"), a["id"], True)
        w.drain()
        assert sorted((r["cents"], r["status"]) for r in t.query("T#urban-nest", "REFUND#")) == [
            (4600, "paid"), (163575, "paid")]
        assert [b["cents"] for b in t.query("BANK")] == [163575]
        assert p.audit.intact("urban-nest", a["conversation_id"])


def test_parallel_writers_do_not_lose_updates(tmp_path):
    """SQLite only: moto does not simulate DynamoDB's isolation."""
    t = open_storage(Settings(sqlite_path=str(tmp_path / "x.sqlite"))).table
    t.write(Put({"pk": "a", "sk": "1", "n": 0}))

    def add():
        for _ in range(20):
            while True:
                try:
                    item = t.get("a", "1")
                    t.write(Put({**item, "n": item["n"] + 1}))
                    break
                except Conflict:
                    continue
    threads = [threading.Thread(target=add) for _ in range(5)]
    [x.start() for x in threads]
    [x.join() for x in threads]
    assert t.get("a", "1")["n"] == 100
