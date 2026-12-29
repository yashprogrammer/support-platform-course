"""Many refunds at once, two workers, and one of them is killed in the middle.
Every refund has to happen, and none may happen twice."""
import signal
import time

from test_runs import wait_for, worker

SHOP, COUNT = "everyday-store", 40


def test_kill_one_of_two_workers_under_load(shop):
    todo = {}
    for o in shop.table.query(f"T#{SHOP}", "ORDER#"):
        if (o["status"] == "delivered" and o["payment_history"][0]["payment_method_id"].startswith("credit")
                and sum(i["price"] for i in o["items"]) <= 5000):       # above that, a person decides
            todo.setdefault(o["user_id"], o)
    todo = dict(list(todo.items())[:COUNT])
    runs = {u: shop.p.runs.start(SHOP, u, f"I want to return order {o['order_id']}") for u, o in todo.items()}
    first, second, start = worker(shop), worker(shop), time.time()

    def confirm_all():
        states = []
        for u in runs:
            r = shop.p.runs.get(SHOP, runs[u]["id"])
            if r["status"] == "waiting_confirmation":
                shop.p.runs.answer(r, True)
            states.append(r["status"])
        return states
    try:
        wait_for(lambda: confirm_all().count("done") >= 5)
        assert confirm_all().count("done") < COUNT, "too fast to test a crash"
        first.send_signal(signal.SIGKILL)
        wait_for(lambda: confirm_all().count("done") == COUNT, 40)
        wait_for(lambda: all(r["status"] == "paid" for r in shop.refunds(SHOP)) and len(shop.refunds(SHOP)) == COUNT)
    finally:
        for p in (first, second):
            p.kill()
            p.wait(5)
    want = sorted(round(sum(i["price"] for i in o["items"]) * 100) for o in todo.values())
    assert sorted(r["cents"] for r in shop.refunds(SHOP)) == want
    assert sorted(b["cents"] for b in shop.bank()) == want
    assert all(sum("on its way" in m for m in shop.chat(r)) == 1 for r in runs.values())
    print(f"{COUNT} refunds in {time.time() - start:.1f} s, one worker killed")
