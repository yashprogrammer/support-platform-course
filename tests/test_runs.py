"""Runs: leases, recovery and real crashes (a separate process is killed)."""
import os
import subprocess
import sys
import time

import pytest

from support_platform.agents.runs import Busy
from support_platform.core import clock


def test_one_message_at_a_time(shop):
    r = shop.p.runs.start("urban-nest", "chen_silva_7485", "hello")
    with pytest.raises(Busy):
        shop.p.runs.start("urban-nest", "chen_silva_7485", "hello again", shop.conversation(r))
    shop.worker.drain()
    again = shop.ask("hello", conversation=shop.conversation(r))
    assert again["status"] == "done" and len(shop.chat(r)) == 4


def test_only_one_worker_gets_a_run(shop):
    r = shop.p.runs.start("urban-nest", "chen_silva_7485", "hello")
    assert shop.p.runs.claim("urban-nest", r["id"])["epoch"] == 1
    assert shop.p.runs.claim("urban-nest", r["id"]) is None
    assert shop.p.runs.recover() == 0                      # its lease is still good


def test_renewing_keeps_a_long_run_alive(make_shop):
    shop = make_shop()
    shop.p.runs.lease = 0.6
    r = shop.p.runs.start("urban-nest", "chen_silva_7485", "hello")
    run = shop.p.runs.claim("urban-nest", r["id"])
    with shop.p.runs.keep_lease(run):
        time.sleep(1.2)
        assert shop.p.runs.recover() == 0
    time.sleep(0.7)
    assert shop.p.runs.recover() == 1


def test_a_run_that_keeps_failing_is_parked(shop, monkeypatch):
    def explode(*a, **k):
        raise RuntimeError("bug")
    monkeypatch.setattr(shop.p.checks, "intake", explode)
    r = shop.ask("hello")
    assert (r["status"], r["attempts"]) == ("parked", 3)
    assert "A person will take over" in shop.chat(r)[-1]
    assert shop.events(r, "alarm") and shop.table.query("T#urban-nest", "TICKET#")


def test_next_message_works_after_a_run_was_cut_off_inside_a_tool(shop, monkeypatch):
    """The saved history must not keep an open tool call: providers reject it."""
    o = shop.orders()[0]["order_id"]
    monkeypatch.setattr(shop.p.gate, "_read", lambda *a: 1 / 0)
    r = shop.ask(f"Where is order {o}?")
    assert r["status"] == "parked"
    monkeypatch.undo()
    r2 = shop.ask(f"Where is order {o}?", conversation=shop.conversation(r))
    assert r2["status"] == "done" and "delivered" in r2["reply"]
    cfg = {"configurable": {"thread_id": f"urban-nest/{r['conversation_id']}"}}
    msgs = shop.p.team.supervisor.get_state(cfg).values["messages"]
    calls = {c["id"] for m in msgs if m.type == "ai" for c in m.tool_calls}
    assert calls == {m.tool_call_id for m in msgs if m.type == "tool"}


# ---------------------------------------------------------------- real crashes
def worker(shop, crash_at=""):
    env = {**os.environ, "SQLITE_PATH": shop.p.cfg.sqlite_path, "LEASE_SECONDS": "1.5", "MODEL": "fake",
           "VISIBILITY_SECONDS": "2", "CRASH_AT": crash_at, "STORE": "sqlite", "APP_ENV": "dev"}
    return subprocess.Popen([sys.executable, "-m", "support_platform.app.worker"], env=env,
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


def wait_for(check, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        if got := check():
            return got
        time.sleep(0.1)
    raise AssertionError("timed out")


@pytest.mark.parametrize("point", ["after_first_tool", "before_refund_saved", "after_refund_saved", "after_provider_paid"])
def test_kill_the_worker_and_the_refund_still_happens_exactly_once(shop, point):
    """Exit code 137 is what a killed process returns. No cleanup code runs."""
    order = next(o for o in shop.orders() if o["payment_history"][0]["payment_method_id"].startswith("credit"))
    order["items"] = order["items"][:1]
    order["items"][0]["price"] = 99.0
    from support_platform.core.ports import Put
    shop.table.write(Put(order))
    run = shop.p.runs.start("urban-nest", "chen_silva_7485", f"I want to return order {order['order_id']}")
    get = lambda: shop.p.runs.get("urban-nest", run["id"])            # noqa: E731
    first, second = worker(shop, point), None
    try:
        def yes():
            if get()["status"] == "waiting_confirmation":
                shop.p.runs.answer(get(), True)
            return True
        wait_for(lambda: yes() and first.poll() is not None)
        assert first.returncode == 137
        second = worker(shop)
        wait_for(lambda: yes() and get()["status"] == "done" and shop.refunds() and shop.refunds()[0]["status"] == "paid")
    finally:
        for p in (first, second):
            if p and p.poll() is None:
                p.terminate()
                p.wait(5)
    assert [r["cents"] for r in shop.refunds()] == [9_900]
    assert [b["cents"] for b in shop.bank()] == [9_900]
    calls = shop.table.query("BANK#CALLS")[0]["calls"]
    assert calls == (2 if point == "after_provider_paid" else 1)      # asked twice, paid once
    assert get()["reply"].startswith("All done") and shop.p.audit.intact("urban-nest", run["conversation_id"])
    assert sum("on its way" in m for m in shop.chat(run)) == 1
    if point == "after_first_tool":
        assert get()["epoch"] >= 2 and [e for e in shop.events(run) if "left off" in e["text"]]


def test_after_a_crash_finished_steps_are_not_repeated(shop, monkeypatch):
    """The order was looked up before the crash, so it is not looked up again."""
    class Died(BaseException):
        pass

    def die():
        raise Died
    f = shop.p.faults
    f.crash_at, f.die = "before_refund_saved", die
    f.marker = type(f.marker)(shop.p.cfg.sqlite_path + ".marker")
    r = shop.ask(f"I want to return order {shop.orders()[0]['order_id']}")
    shop.p.runs.answer(r, True)
    with pytest.raises(Died):
        shop.worker.drain()
    clock.travel(60)
    shop.worker.sweep()
    shop.worker.drain()
    r = shop.p.runs.get("urban-nest", r["id"])
    assert r["status"] == "done" and len(shop.refunds()) == 1
    looked_up = [e for e in shop.events(r, "tool_result") if e["text"] == "get_order_details"]
    assert len(looked_up) == 1