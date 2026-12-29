"""The evaluation: 74 support situations from τ²-bench with known answers.

Each situation gets a fresh shop. The whole request goes in the first message,
an automatic customer says yes when asked, and this is graded:

  tools   the changes the agents made, with their exact values
  state   the customer's orders and account afterwards, compared with what the
          answer key produces. Plain code decides, no AI judge.

    uv run python -m support_platform.evals.situations                     # check the evaluation itself
    uv run python -m support_platform.evals.situations --model openai:<m> --limit 20

`--model oracle` (the default) is not an AI. It copies the answer key through
the real agents, tools, policy and database, which proves that the platform
can carry out every correct answer. It says nothing about how good a model is.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import pathlib
import re
import shutil
import tempfile
import time
from copy import deepcopy
from dataclasses import dataclass, field

from langchain_core.messages import AIMessage

from ..app.platform import build
from ..core.config import ROOT, Settings
from ..core.keys import new_id
from ..shop.seed import load
from ..shop.shop import WRITES, NotPossible, plan

DATA, SHOP = ROOT / "data" / "tau2", "everyday-store"
OWNER = {t: "order_agent" if t.startswith("modify") else "refund_agent" for t in WRITES}
# Situations where the customer changes their mind when asked to confirm.
SAYS_NO = {"24"}


@dataclass
class Task:
    id: str
    user_id: str
    message: str
    actions: list[dict]                       # the changes in the answer key


@dataclass
class Result:
    task: Task
    expected: list[dict] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)
    reply: str = ""
    state_ok: bool = False
    seconds: float = 0

    @property
    def tools_ok(self) -> bool:
        key = lambda a: json.dumps(a, sort_keys=True)                    # noqa: E731
        return sorted(map(key, self.calls)) == sorted(map(key, self.expected))

    @property
    def passed(self) -> bool:
        return self.state_ok and self.tools_ok


def tidy(name: str, args: dict) -> dict:
    """Same meaning, same form: item swaps in any order count as equal, and the
    customer comes from the sign-in, so it is not an argument here."""
    args = {k: v for k, v in args.items() if k != "user_id"}
    if "new_item_ids" in args:
        pairs = sorted(zip(args["item_ids"], args["new_item_ids"], strict=True))
        args |= {"item_ids": [p[0] for p in pairs], "new_item_ids": [p[1] for p in pairs]}
    elif "item_ids" in args:
        args["item_ids"] = sorted(args["item_ids"])
    return {"name": name, "args": args}


def _customer(raw: dict, users: dict, orders: dict) -> str:
    """Who is signed in. The answer key looks the customer up in different
    ways, and some of its lookups fail on purpose, so try them all."""
    steps = [a["arguments"] for a in raw["evaluation_criteria"]["actions"]]
    for g in steps:
        if g.get("user_id") in users:
            return g["user_id"]
        if g.get("order_id") in orders:
            return orders[g["order_id"]]["user_id"]
    for g in steps:
        for u, v in users.items():
            if v["email"].lower() == g.get("email", "").lower() or (
                    (v["name"]["first_name"], v["name"]["last_name"], v["address"]["zip"])
                    == (g.get("first_name"), g.get("last_name"), g.get("zip"))):
                return u
    text = json.dumps(raw["user_scenario"])
    named = [u for u, v in users.items()
             if u in text or f"{v['name']['first_name']} {v['name']['last_name']}" in text]
    return next((u for u in named if users[u]["address"]["zip"] in text), named[0])


SWAPS = [("you are", "I am"), ("you're", "I'm"), ("you were", "I was"), ("yourself", "myself"), ("yours", "mine"),
         ("your", "my"), ("you", "I")]


def first_person(text: str) -> str:
    """The situations are written as stage directions ("You want to …"). A
    customer would write "I want to …"."""
    for old, new in SWAPS:
        text = re.sub(rf"\b{old}\b", lambda m, new=new: new[0].upper() + new[1:] if m.group()[0].isupper() else new,
                      text, flags=re.I)
    return text


ASKS = re.compile(r"\?|\bconfirm|\breply\b|\blet me know|\bplease (share|provide|send|tell)", re.I)


def answer(task: Task) -> str:
    """What a cooperative customer says when the agent asks something."""
    if task.id in SAYS_NO:
        return "No, leave it."
    return "Yes, if that is what I asked for. Everything you need is in my first message."


def tasks() -> list[Task]:
    """74 situations. Another 40 stay in the drawer until 14 Release gate."""
    db = json.loads((DATA / "db.json").read_text())
    held = set(json.loads((DATA / "split_tasks.json").read_text())["test"])
    out = []
    for raw in json.loads((DATA / "tasks.json").read_text()):
        i = raw["user_scenario"]["instructions"]
        about = " ".join(i[k] for k in ("reason_for_call", "known_info", "task_instructions") if i.get(k))
        actions = [tidy(a["name"], a["arguments"]) for a in raw["evaluation_criteria"]["actions"] if a["name"] in WRITES]
        for a in actions:
            if a["name"] == "return_delivered_order_items":              # here the agent also chooses the amount
                price = {i["item_id"]: i["price"] for i in db["orders"][a["args"]["order_id"]]["items"]}
                a["args"]["amount"] = round(sum(price[i] for i in a["args"]["item_ids"]), 2)
        if raw["id"] not in held:
            user_id = _customer(raw, db["users"], db["orders"])
            text = first_person(about)
            out.append(Task(raw["id"], user_id, text, actions))
    return out


# ---------------------------------------------------------------- the oracle
class Oracle:
    """Plays the answer key through the real agents. `spoil` breaks one answer,
    to check that the grader notices."""

    def __init__(self, task: Task, spoil: str = ""):
        self.todo, self.bound = deepcopy(task.actions), []
        if spoil == "skip" and self.todo:
            self.todo.pop()
        elif spoil == "wrong_value" and self.todo:
            a = self.todo[-1]["args"]
            for k, v in (("reason", "ordered by mistake" if a.get("reason") == "no longer needed" else "no longer needed"),
                         ("zip", "00000"), ("item_ids", a.get("item_ids", [])[:1])):
                if k in a and a[k] != v:
                    a[k] = v
                    if k == "item_ids" and "new_item_ids" in a:
                        a["new_item_ids"] = a["new_item_ids"][:1]
                    break
            else:
                self.todo.pop()

    def bind_tools(self, tools, **k):
        other = object.__new__(Oracle)
        other.__dict__ |= {**self.__dict__, "bound": [t.name for t in tools]}
        return other

    def invoke(self, messages, **k):
        if messages[-1].type == "tool" and messages[-1].name in OWNER:
            self.todo.pop(0)                              # this one is finished
        if not self.todo:
            return AIMessage("Everything you asked for is taken care of.")
        name, args = self.todo[0]["name"], self.todo[0]["args"]
        if name in self.bound:
            return AIMessage("", tool_calls=[{"name": name, "args": args, "id": new_id("call")}])
        if f"ask_{OWNER[name]}" in self.bound:
            return AIMessage("", tool_calls=[{"name": f"ask_{OWNER[name]}", "args": {"request": "next step"},
                                              "id": new_id("call")}])
        return AIMessage("My part is finished.")


# ---------------------------------------------------------------- running
def fresh_shop(folder: pathlib.Path) -> pathlib.Path:
    path = folder / "seed.sqlite"
    p = build(Settings(sqlite_path=str(path)))
    load(p.storage.table, p.search, tenants=(SHOP,))
    p.storage.table.db.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    return path


def _facts(item: dict) -> dict:
    drop = ("pk", "sk", "v", "placed_at", "delivered_at")
    return json.loads(json.dumps({k: v for k, v in item.items() if k not in drop}), parse_int=float)


def _expected(task: Task, table, shop: str = SHOP) -> tuple[list[dict], dict]:
    """The changes that should succeed and the account after them, worked out
    without any agent. A few answer keys contain a change the shop must refuse."""
    works = []
    user = table.get(f"T#{shop}", f"USER#{task.user_id}")
    orders = {o: table.get(f"T#{shop}", f"ORDER#{o}") for o in user["orders"]}
    products = {p["product_id"]: p for p in table.query(f"T#{shop}", "PRODUCT#")}
    for a in task.actions:
        order = orders.get(a["args"].get("order_id"))
        try:
            done = plan(a["name"], a["args"], order=order, user=user, products=products)
        except NotPossible:
            continue
        works.append(a)
        user = done.user or user
        if done.order:
            orders[done.order["order_id"]] = done.order
    return works, {"user": _facts(user), **{o: _facts(v) for o, v in orders.items()}}


def _changes(result: Result, table, runs: list[dict], shop: str = SHOP) -> None:
    """What the agents really changed."""
    for r in runs:
        pk = f"T#{shop}#R#{r['id']}"
        result.calls += [tidy(e["data"]["tool"], e["data"]["args"]) for e in table.query(pk, "EV#")
                         if e["kind"] == "tool_result" and e["data"]["tool"] in WRITES
                         and e["data"]["result"].startswith("DONE")]


def _account(table, user_id: str, shop: str = SHOP) -> dict:
    """The customer and all their orders, as they are now."""
    user = table.get(f"T#{shop}", f"USER#{user_id}")
    return {"user": _facts(user), **{o: _facts(table.get(f"T#{shop}", f"ORDER#{o}")) for o in user["orders"]}}


def run_task(task: Task, seed: pathlib.Path, model: str = "oracle", spoil: str = "", turns: int = 4) -> Result:
    with tempfile.TemporaryDirectory() as folder:
        path = pathlib.Path(folder) / "shop.sqlite"
        shutil.copy(seed, path)
        cfg = {"sqlite_path": str(path)}
        if model == "oracle":
            player = Oracle(task, spoil)
            p = build(Settings(**cfg), model_factory=lambda n: player)
        else:
            p = build(Settings.from_env(model=model, **cfg))
        table, start = p.storage.table, time.time()
        result = Result(task)
        result.expected, expected = _expected(task, table)
        run = p.runs.start(SHOP, task.user_id, task.message)
        all_runs, conversation = [run], None
        for _ in range(turns * 4):
            p.engine.work(SHOP, run["id"])
            run = p.runs.get(SHOP, run["id"])
            if len(all_runs) >= turns or not ASKS.search(run.get("reply", "")):
                break
            conversation = p.runs.conversation(SHOP, task.user_id, run["conversation_id"])
            run = p.runs.start(SHOP, task.user_id, answer(task), conversation)
            all_runs.append(run)
        _changes(result, table, all_runs)
        result.state_ok, result.reply = _account(table, task.user_id) == expected, run.get("reply", "")
        result.seconds = time.time() - start
        return result


def save(name: str, model: str, results: list[Result]) -> None:
    calls = lambda xs: [(x["name"], x["args"]) for x in xs]                # noqa: E731
    path = ROOT / "evals" / "results" / f"{time.strftime('%Y-%m-%d')}-{name}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({
        "setup": model, "split": "practice", "date": time.strftime("%Y-%m-%d"),
        "situations": [{"id": r.task.id, "passed": r.passed, "seconds": round(r.seconds, 1),
                        "message": r.task.message, "expected": calls(r.expected),
                        "got": calls(r.calls), "reply": r.reply}
                       for r in results]}, indent=1, ensure_ascii=False))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="oracle")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--spoil", default="", choices=["", "skip", "wrong_value"])
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--save", default="", help="keep the results for the report page, under this name")
    a = ap.parse_args()
    todo = tasks()[:a.limit or None]
    with tempfile.TemporaryDirectory() as folder:
        seed = fresh_shop(pathlib.Path(folder))
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            results = list(pool.map(lambda t: run_task(t, seed, a.model, a.spoil), todo))
    for r in results:
        if not r.passed:
            print(f"FAIL {r.task.id:>4}  tools {'ok ' if r.tools_ok else 'BAD'}  state {'ok ' if r.state_ok else 'BAD'}  {r.reply[:90]!r}")
    if a.save:
        save(a.save, a.model, results)
    passed = sum(r.passed for r in results)
    print(f"\n{a.model}: {passed} of {len(todo)} situations passed, {sum(r.seconds for r in results) / len(results):.1f} s each")
    return 0 if passed == len(todo) else 1


if __name__ == "__main__":
    raise SystemExit(main())
