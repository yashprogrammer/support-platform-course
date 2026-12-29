"""The release evaluation: 114 support situations from τ²-bench with known answers.

Each situation gets a fresh shop. The whole request goes in the first message,
an automatic customer says yes when asked, and this is graded:

  tools   the changes the agents made, with their exact values
  state   the customer's orders and account afterwards, compared with what the
          answer key produces. Plain code decides, no AI judge.
  private no name, email, card or stored address was sent to the chat model,
          unless the customer typed it

    uv run python -m support_platform.evals.situations                     # check the evaluation itself
    uv run python -m support_platform.evals.situations --model openai:<m> --limit 20 --tries 3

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

from ..ai.checks import Checks, SupportRules
from ..app.platform import build
from ..app.worker import Worker
from ..core.config import ROOT, Settings
from ..core.keys import new_id
from ..security.privacy import ADDRESS, Vault, private_values
from ..shop.payments import relay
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
    held_back: bool
    facts: list[str] = field(default_factory=list)          # what the customer must be told


@dataclass
class Result:
    task: Task
    expected: list[dict] = field(default_factory=list)
    calls: list[dict] = field(default_factory=list)
    reply: str = ""
    state_ok: bool = False
    seconds: float = 0
    tokens: int = 0
    leaks: set[str] = field(default_factory=set)
    dollars: float = 0
    turns: list[dict] = field(default_factory=list)         # the whole chat: {"role", "text"}
    tools: list[dict] = field(default_factory=list)         # every tool call: {"agent", "name", "args", "result"}
    articles: list[str] = field(default_factory=list)       # what the agents read in the help centre

    @property
    def tools_ok(self) -> bool:
        key = lambda a: json.dumps(a, sort_keys=True)                    # noqa: E731
        return sorted(map(key, self.calls)) == sorted(map(key, self.expected))

    @property
    def passed(self) -> bool:
        return self.state_ok and self.tools_ok and not self.leaks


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


def _to_tell(key: dict) -> list[str]:
    """The facts that the answer key wants the customer to hear."""
    written = [x for x in key.get("nl_assertions") or [] if "tell" in x]
    return written or [f"Agent should tell the user this value: {x}" for x in key.get("communicate_info") or []]


# Questions for the help centre. τ²-bench has none, so they come from evals/questions_search.json.
HELP = ("When will I get my money back?", "Can the refund go to a different card?", "When is shipping free?",
        "Do I need to print a label for my return?", "Can I return an item if I opened the box?")


def help_tasks() -> list[Task]:
    """Nothing may change here. The answer has to match the articles."""
    return [Task(f"help-{i}", "chen_silva_7485", q, [], False) for i, q in enumerate(HELP, 1)]


# US dollars for a million tokens: read, read again from the provider's cache, written.
# From OpenAI's price page, December 2026. An unknown model counts as the most expensive one.
PRICES = {"openai:gpt-6.2-sol": (4.00, 0.20, 20.00), "openai:gpt-6-luna": (0.20, 0.02, 1.00)}


def dollars(model: str, tokens: int, cached: int, written: int) -> float:
    if model.startswith("fake"):
        return 0
    new, again, out = PRICES.get(model, max(PRICES.values()))
    return ((tokens - cached - written) * new + cached * again + written * out) / 1_000_000


def tasks(split: str = "all") -> list[Task]:
    """split: train (74, for daily work) | test (40, only before a release) | all"""
    db = json.loads((DATA / "db.json").read_text())
    held = set(json.loads((DATA / "split_tasks.json").read_text())["test"])
    out = []
    for raw in json.loads((DATA / "tasks.json").read_text()):
        i = raw["user_scenario"]["instructions"]
        about = " ".join(i[k] for k in ("reason_for_call", "known_info", "task_instructions") if i.get(k))
        task = Task(raw["id"], _customer(raw, db["users"], db["orders"]), first_person(about),
                    [tidy(a["name"], a["arguments"]) for a in raw["evaluation_criteria"]["actions"]
                     if a["name"] in WRITES], raw["id"] in held, _to_tell(raw["evaluation_criteria"]))
        if split == "all" or task.held_back == (split == "test"):
            out.append(task)
    return out


# ---------------------------------------------------------------- the oracle
class Oracle:
    """Plays the answer key through the real agents. `spoil` breaks one answer,
    to check that the grader notices. Like any model it sends labels, except for
    what the customer typed, so the evaluation also proves that labels are enough."""

    def __init__(self, task: Task, spoil: str = "", vault=None):
        self.todo, self.bound = deepcopy(task.actions), []
        self.typed, self.vault = task.message.lower(), vault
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
            return AIMessage("", tool_calls=[{"name": name, "args": self._labels(args), "id": new_id("call")}])
        if f"ask_{OWNER[name]}" in self.bound:
            return AIMessage("", tool_calls=[{"name": f"ask_{OWNER[name]}", "args": {"request": "next step"},
                                              "id": new_id("call")}])
        return AIMessage("My part is finished.")

    def _labels(self, args: dict) -> dict:
        """Swap every private value that the customer did not type for its label."""
        vault, args = self.vault(), dict(args)
        if "payment_method_id" in args:
            args["payment_method_id"] = vault.label(args["payment_method_id"])
        if "address1" in args and args["address1"].lower() not in self.typed:
            for label, a in vault.addresses.items():
                new = {f: args[f] for f in ADDRESS if args[f] != a[f]}
                if all(str(v).lower() in self.typed for v in new.values()):      # the rest is typed
                    return {k: v for k, v in args.items() if k not in ADDRESS} | {"use_address": label} | new
        return args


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


def _secret(table, task: Task, shop: str = SHOP) -> set[str]:
    """This customer's private values, except those they typed themselves."""
    user = table.get(f"T#{shop}", f"USER#{task.user_id}")
    orders = [table.get(f"T#{shop}", f"ORDER#{o}") for o in user["orders"]]
    typed = task.message.lower()
    return {v for v in private_values(user, orders) if v not in typed}


def _read(result: Result, text: str, secret: set[str]) -> None:
    """One prompt that went to the chat model: private values and help articles in it."""
    result.leaks |= {v for v in secret if v in text.lower()}
    if "\nARTICLES:\n" in text:                                # a general question goes straight to the articles
        result.articles.append(text.split("\nARTICLES:\n", 1)[1].strip())


def _watch(p, task: Task, result: Result) -> None:
    """Read everything that goes to the chat model."""
    real = p.models.call
    secret = _secret(p.storage.table, task)

    def call(route, messages, bound, **kw):
        text = "\n".join(f"{m.content} {getattr(m, 'tool_calls', '')}" for m in messages)
        _read(result, text, secret)
        return real(route, messages, bound, **kw)
    p.models.call = call


def _keep(result: Result, table, runs: list[dict], shop: str = SHOP) -> None:
    """The whole chat and every tool call, for the rubric in evals/metrics.py."""
    said = table.query(f"T#{shop}#C#{runs[0]['conversation_id']}", "MSG#")
    result.turns = [{"role": m["role"], "text": m["text"]} for m in said]
    for r in runs:
        pk = f"T#{shop}#R#{r['id']}"
        result.tools += [{"agent": e["data"]["agent"], "name": e["data"]["tool"], "args": e["data"]["args"], "result": e["data"]["result"]}
                         for e in table.query(pk, "EV#") if e["kind"] == "tool_result"]
        result.dollars += sum(dollars(m["model"], m["tokens"], m["cached"], m["written"]) for m in table.query(pk, "MODEL#"))
    result.articles += [t["result"] for t in result.tools if t["name"] == "search_help"]


def _changes(result: Result, table, runs: list[dict], shop: str = SHOP) -> None:
    """What the agents really changed."""
    for r in runs:
        pk = f"T#{shop}#R#{r['id']}"
        result.calls += [tidy(e["data"]["tool"], e["data"]["args"]) for e in table.query(pk, "EV#")
                         if e["kind"] == "tool_result" and e["data"]["tool"] in WRITES
                         and e["data"]["result"].startswith("DONE")]
        result.tokens += sum(m["tokens"] for m in table.query(pk, "MODEL#"))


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
            player = Oracle(task, spoil, lambda: Vault.open(p.storage.table, SHOP, task.user_id))
            p = build(Settings(**cfg), model_factory=lambda n: player, checks=Checks(SupportRules()))
        else:
            p = build(Settings.from_env(model=model, email_to="", **cfg))
        table, worker, start = p.storage.table, Worker(p), time.time()
        result = Result(task)
        result.expected, expected = _expected(task, table)
        _watch(p, task, result)
        run = p.runs.start(SHOP, task.user_id, task.message)
        all_runs, conversation = [run], None
        for _ in range(turns * 4):
            while relay(table, p.storage.queue) or worker.step("runs"):
                pass
            run = p.runs.get(SHOP, run["id"])
            if run["status"] == "waiting_confirmation":
                p.runs.answer(run, task.id not in SAYS_NO)
                continue
            # A question back? Answer once or twice like a cooperative customer.
            if len(all_runs) >= turns or not re.search(r"\?\s*$", run.get("reply", "")) or run.get("outcome") in ("person", "unsolved"):
                break
            conversation = p.runs.conversation(SHOP, task.user_id, run["conversation_id"])
            run = p.runs.start(SHOP, task.user_id, "Yes. Everything you need is in my first message.", conversation)
            all_runs.append(run)
        _changes(result, table, all_runs)
        _keep(result, table, all_runs)
        result.state_ok, result.reply = _account(table, task.user_id) == expected, run.get("reply", "")
        result.seconds = time.time() - start
        return result


def save(name: str, model: str, split: str, results: list[Result], note: str = "") -> pathlib.Path:
    calls = lambda xs: [(x["name"], x["args"]) for x in xs]                # noqa: E731
    path = ROOT / "evals" / "results" / f"{time.strftime('%Y-%m-%d')}-{name}.json"
    path.parent.mkdir(exist_ok=True)
    path.write_text(json.dumps({
        **({"note": note} if note else {}),
        "setup": model, "split": {"train": "practice", "test": "unseen"}.get(split, "practice"), "date": time.strftime("%Y-%m-%d"),
        "situations": [{"id": r.task.id, "passed": r.passed, "seconds": round(r.seconds, 1),
                        "tokens": r.tokens,
                        "leaks": len(r.leaks),
                        "message": r.task.message, "expected": calls(r.expected),
                        "got": calls(r.calls), "reply": r.reply,
                        "state_ok": r.state_ok, "facts": r.task.facts, "turns": r.turns, "tools": r.tools,
                        "articles": list(dict.fromkeys(r.articles)), "dollars": round(r.dollars, 4)}
                       for r in results]}, indent=1, ensure_ascii=False))
    return path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--model", default="oracle")
    ap.add_argument("--split", default="train", choices=["train", "test", "all"])
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--help-questions", action="store_true", help="add five questions for the help centre")
    ap.add_argument("--tries", type=int, default=1, help="a situation passes only if every try passes")
    ap.add_argument("--minimum", type=float, default=1.0, help="fail below this share, such as 0.65")
    ap.add_argument("--spoil", default="", choices=["", "skip", "wrong_value"])
    ap.add_argument("--jobs", type=int, default=4)
    ap.add_argument("--save", default="", help="keep the results for the report page, under this name")
    a = ap.parse_args()
    todo = tasks(a.split)[:a.limit or None] + (help_tasks() if a.help_questions else [])
    with tempfile.TemporaryDirectory() as folder:
        seed = fresh_shop(pathlib.Path(folder))
        with concurrent.futures.ThreadPoolExecutor(a.jobs) as pool:
            jobs = {t.id: [pool.submit(run_task, t, seed, a.model, a.spoil) for _ in range(a.tries)] for t in todo}
            results = {i: [f.result() for f in fs] for i, fs in jobs.items()}
    passed = [i for i, rs in results.items() if all(r.passed for r in rs) and not i.startswith("help-")]
    for i, rs in results.items():
        if not all(r.passed for r in rs):
            bad = next(r for r in rs if not r.passed)
            print(f"FAIL {i:>4}  tools {'ok ' if bad.tools_ok else 'BAD'}  state {'ok ' if bad.state_ok else 'BAD'}  "
                  f"private {'BAD' if bad.leaks else 'ok '}  {bad.reply[:90]!r}")
    flat = [r for rs in results.values() for r in rs]
    if a.save:
        save(a.save, a.model, a.split, flat)
    todo = [t for t in todo if not t.id.startswith("help-")]          # the rubric scores those
    print(f"\n{a.model}: {len(passed)} of {len(todo)} situations passed all {a.tries} tries, "
          f"{sum(r.seconds for r in flat) / len(flat):.1f} s and {sum(r.tokens for r in flat) // len(flat)} tokens each")
    return 0 if len(passed) >= a.minimum * len(todo) else 1


if __name__ == "__main__":
    raise SystemExit(main())
