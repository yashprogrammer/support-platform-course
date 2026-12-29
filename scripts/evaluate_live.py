"""Give the evaluation situations to the app that runs on AWS.

    export AWS_PROFILE=support-platform
    uv run --extra local-search python scripts/evaluate_live.py --budget 1.50 --save live
    uv run --group evals python evals/score.py evals/results/<date>-live.json      # the ten metrics
    uv run python -m support_platform.evals.report

The situations go to a shop of their own, called "evaluation". It has copies of the
Everyday Store's customers and orders, sends no emails, and no customer can sign in to it.
The other shops are not touched. This laptop only sends the messages and reads the
results: the agents run in the same Lambda functions that answer real customers.

It costs money, so it stops before it goes over --budget (US dollars, for the agents).
"""
from __future__ import annotations

import argparse
import json
import threading
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from aws import ROOT, help_centre

from support_platform.agents.runs import Runs
from support_platform.core import keys
from support_platform.core.ports import Delete, Put
from support_platform.evals.situations import (
    SAYS_NO,
    Result,
    Task,
    _account,
    _changes,
    _expected,
    _keep,
    _read,
    _secret,
    help_tasks,
    save,
    tasks,
)
from support_platform.shop.seed import load, order_item

SHOP, MODEL = "evaluation", "openai:gpt-6.2-sol"
DB = json.loads((ROOT / "data" / "tau2" / "db.json").read_text())
WAIT, MOST = 240, 0.15             # seconds for one answer, and dollars we keep free for each running situation


def remove(table, pk: str, prefix: str = "") -> None:
    rows = table.query(pk, prefix)
    for i in range(0, len(rows), 50):
        table.write(*(Delete(r["pk"], r["sk"]) for r in rows[i:i + 50]))


def open_shop(table, search) -> None:
    """Load the shop the first time. Later, only clear what the last evaluation left."""
    if not table.get(keys.shop(SHOP), "DOCS"):
        print("loading the evaluation shop:", load(table, search, tenants=(SHOP,)))
    for left in ("REFUND#", "APPROVAL#", "TICKET#"):
        remove(table, keys.shop(SHOP), left)
    remove(table, keys.cache(SHOP, search.version(SHOP)), "Q#")         # a ready answer would hide what the agents do


def fresh(table, user_id: str) -> None:
    """This customer's orders, account and memory as they were on the first day."""
    remove(table, keys.user(SHOP, user_id))
    user = DB["users"][user_id]
    table.write(Put({"pk": keys.shop(SHOP), "sk": f"USER#{user_id}", **user}, force=True),
                *(Put(order_item(SHOP, DB["orders"][o]), force=True) for o in user["orders"]))


def wait(runs: Runs, run: dict) -> dict:
    end = time.time() + WAIT
    while time.time() < end:
        time.sleep(1)
        run = runs.get(SHOP, run["id"])
        if run["status"] not in ("queued", "running"):
            return run
    return {**run, "reply": f"(no answer in {WAIT} seconds)", "outcome": "unsolved"}


def account(table, user_id: str) -> dict:
    """The account after the changes. On AWS the payment worker also pays, and a refund to a
    gift card raises its balance. The answer key stops before that, so take it off again."""
    for _ in range(30):
        orders = table.get(keys.shop(SHOP), f"USER#{user_id}")["orders"]
        refunds = [r for r in table.query(keys.shop(SHOP), "REFUND#") if r["order_id"] in orders]
        if all(r["status"] == "paid" for r in refunds):
            break
        time.sleep(1)
    now = _account(table, user_id, SHOP)
    for move in (m for r in refunds for m in r["money"] if m["done"] and m["method"].startswith("gift_card")):
        card = now["user"]["payment_methods"][move["method"]]
        card["balance"] = round(card["balance"] - move["cents"] / 100, 2)
    return now


def play(task: Task, table, turns: int = 4) -> Result:
    """The same rules as on the laptop, see run_task in evals/situations.py."""
    fresh(table, task.user_id)
    runs, result, start = Runs(table), Result(task), time.time()
    result.expected, expected = _expected(task, table, SHOP)
    secret = _secret(table, task, SHOP)
    run = runs.start(SHOP, task.user_id, task.message)
    all_runs = [run]
    for _ in range(turns * 4):
        run = wait(runs, run)
        if run["status"] == "waiting_confirmation":
            runs.answer(run, task.id not in SAYS_NO)
            continue
        if len(all_runs) >= turns or not run.get("reply", "").rstrip().endswith("?") or run.get("outcome") in ("person", "unsolved"):
            break
        conversation = runs.conversation(SHOP, task.user_id, run["conversation_id"])
        run = runs.start(SHOP, task.user_id, "Yes. Everything you need is in my first message.", conversation)
        all_runs.append(run)
    _changes(result, table, all_runs, SHOP)
    prompts = [row["text"] for r in all_runs for row in table.query(keys.run(SHOP, r["id"]), "PROMPT#")]
    assert prompts or not result.tokens, "the live app does not keep its prompts: deploy the current version first"
    for text in prompts:
        _read(result, text, secret)
    _keep(result, table, all_runs, SHOP)
    result.state_ok, result.reply = account(table, task.user_id) == expected, run.get("reply", "")
    result.seconds = time.time() - start
    return result


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", default="test", choices=["train", "test", "all"])
    ap.add_argument("--ids", default="", help="only these situations, such as 32,36")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--budget", type=float, default=1.50, help="US dollars for the agents")
    ap.add_argument("--jobs", type=int, default=3)
    ap.add_argument("--save", default="live")
    a = ap.parse_args()
    todo = tasks("all" if a.ids else a.split)
    todo = [t for t in todo if t.id in a.ids.split(",")] if a.ids else sorted(todo, key=lambda t: not t.facts)
    todo = help_tasks() + todo[:a.limit or None]
    table, search = help_centre()
    open_shop(table, search)
    done, running, skipped, room, busy = [], [], [], threading.Condition(), defaultdict(threading.Lock)

    def enough() -> bool:
        return sum(r.dollars for r in done) + MOST * (len(running) + 1) <= a.budget

    def one(task: Task) -> None:
        with busy[task.user_id]:                      # two situations of one customer would disturb each other
            with room:                                # wait for the others, their real cost is lower than MOST
                room.wait_for(lambda: enough() or not running)
                if not enough():
                    return skipped.append(task.id)
                running.append(task.id)
            result = None
            try:
                result = play(task, table)
            finally:
                with room:
                    if result:
                        done.append(result)
                    running.remove(task.id)
                    room.notify_all()
        print(f"{'ok  ' if result.passed else 'FAIL'} {task.id:>7}  {result.seconds:4.0f} s  ${result.dollars:.3f}  "
              f"tools {result.tools_ok}  state {result.state_ok}  private {not result.leaks}  {result.reply[:80]!r}", flush=True)

    with ThreadPoolExecutor(a.jobs) as pool:
        errors = [e for f in [pool.submit(one, t) for t in todo] if (e := f.exception())]
    done.sort(key=lambda r: [t.id for t in todo].index(r.task.id))
    if done:
        cost = sum(r.dollars for r in done)
        note = f"The live app on AWS. About ${cost:.2f} for the agents." + (f" {len(skipped)} situations were left out to stay in the budget." if skipped else "")
        print(f"\nsaved {save(a.save, f'{MODEL} on AWS', a.split, done, note)}\n{note}")
    if errors:
        raise SystemExit(f"{len(errors)} situations could not be run: {errors[0]!r}")


if __name__ == "__main__":
    main()
