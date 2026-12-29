"""One customer message, from start to finish.

    redact → 1 intake ─┬─ attack → polite refusal
                       ├─ person → a human takes over
                       ├─ faq    → cache, else search + write + check + cache
                       └─ request→ supervisor and its team (may pause for a yes)
    → 5 answer check (one rewrite, then a human) → save → 7 resolution

Runs in a worker, not in the web server. Every step is saved, so `work()` can
be called again after a crash and picks up where it stopped.
"""
from __future__ import annotations

import json
import logging
import re

from langchain_core.messages import AIMessage, HumanMessage, ToolMessage
from langgraph.types import Command

from ..ai.checks import Checks, Verdict, recorder, wrong_numbers
from ..ai.models import BudgetSpent, ModelGateway, NoModel, Scope, scope
from ..core import keys
from ..core.journal import event, message
from ..core.ports import Put, Table
from ..core.redact import hide_typed
from ..core.tenants import TENANTS
from ..core.tracing import traced
from ..knowledge import citations
from ..knowledge.search import Search
from ..security.identity import Handoff, Identity
from ..security.privacy import Vault
from ..security.switches import AgentOff, is_off
from .agents import Acting, Team
from .runs import Runs, ticket
from .toolgate import LeaseLost

log = logging.getLogger(__name__)
REFUSAL = "I can't help with that. I can help with your own orders, returns, refunds and questions about the shop."
TO_PERSON = "I want to get this right, so a person will take over from here. They will reply in this chat."
# The reply itself tells the customer that somebody will take care of it.
PROMISED = re.compile(r"\b(person|human|colleague|specialist|someone|somebody|team member)\b[^.\n]{0,40}\b(will|is going to)\b", re.I)
SEVERAL = re.compile(r"[,;]|\?.*\?|\b(and|also|plus)\b", re.I | re.S)        # maybe more than one question
BUSY = "We are very busy right now, so a person will take over from here. They will reply in this chat."


class Engine:
    def __init__(self, table: Table, runs: Runs, team: Team, checks: Checks, search: Search,
                 models: ModelGateway, identity: Identity):
        self.table, self.runs, self.team, self.checks = table, runs, team, checks
        self.search, self.models, self.identity = search, models, identity

    # ------------------------------------------------------------ the worker calls this
    def work(self, tenant: str, run_id: str) -> str:
        """Do as much of the run as possible. Returns its new status."""
        run = self.runs.claim(tenant, run_id)
        if run is None:
            return "skipped"
        token = scope.set(Scope(tenant, run["conversation_id"], run_id))
        writer = recorder.set(lambda v: self._record(run, v))
        try:
            with self.runs.keep_lease(run):
                return self._advance(run)
        except LeaseLost:
            log.warning("run %s was taken over by another worker", run_id)
            return "lost"
        except (BudgetSpent, NoModel) as e:
            log.error("run %s: %s", run_id, e)
            return self._finish(run, BUSY, person=type(e).__name__)
        except AgentOff as e:
            log.warning("run %s: %s is switched off", run_id, e)
            return self._finish(run, TO_PERSON, person="agent_off")
        except Exception:
            log.exception("run %s failed on attempt %s", run_id, run["attempts"])
            self.runs.retry_later(run)
            return "retry"
        finally:
            recorder.reset(writer)
            scope.reset(token)

    def _record(self, run: dict, v: Verdict) -> None:
        self.table.write(event(run["tenant"], run["id"], "check", f"{v.check}: {v.value}",
                               check=v.check, value=v.value, p=round(v.p, 3), source=v.source))

    # ------------------------------------------------------------ the flow
    def _advance(self, run: dict) -> str:
        config = {"configurable": {"thread_id": f"{run['tenant']}/{run['conversation_id']}"},
                  "recursion_limit": 60, **traced(run)}
        text = hide_typed(run["input"])
        snapshot = self.team.supervisor.get_state(config)
        started = any(m.id == run["id"] for m in snapshot.values.get("messages", []))
        if not started:
            kind = self.checks.intake(text)
            if kind == "attack":
                return self._finish(run, REFUSAL, config=config)
            if kind == "person":
                return self._finish(run, TO_PERSON, person="intake", config=config)
            if kind == "faq":
                return self._faq(run, text, config)
            step = {"messages": [*_unanswered(snapshot), HumanMessage(text, id=run["id"])]}
        elif snapshot.interrupts and run.get("answer", {}).get("interrupt") == snapshot.interrupts[0].id:
            step = Command(resume={snapshot.interrupts[0].id: run["answer"]})
        elif snapshot.interrupts:                       # crashed right after asking
            return self._wait(run, snapshot.interrupts[0])
        else:
            step = None                                 # crashed mid-way: continue
        context = Acting(self.identity.sign_handoff(Handoff(
            run["tenant"], run["user_id"], "supervisor", run["id"], run["conversation_id"], run["epoch"])),
            self._briefing(run))
        reply = self._run_team(step, config, context, snapshot)
        if not isinstance(reply, str):
            return self._wait(run, reply)
        evidence, actions = self._evidence(run)
        if self.checks.answer_unsupported(reply, evidence, actions):
            bad = ", ".join(sorted(wrong_numbers(reply, evidence, actions)))
            redo = HumanMessage("[The last reply was not sent, because it had claims the tools do not support"
                                + (f": the numbers {bad}" if bad else "") +
                                ". Write it again using only facts from the agents' reports.]")
            reply = self._run_team({"messages": [redo]}, config, context, snapshot)
            evidence, actions = self._evidence(run)
            if not isinstance(reply, str) or self.checks.answer_unsupported(reply, evidence, actions):
                return self._finish(run, TO_PERSON, person="answer_check")
        return self._finish(run, reply)

    def _run_team(self, step, config, context, snapshot):
        """Returns the reply, or the open question if the team needs a yes."""
        if step is None and not snapshot.next:          # finished before the crash
            return str(snapshot.values["messages"][-1].text)
        out = self.team.supervisor.invoke(step, config, context=context, durability="sync")
        if waiting := self.team.supervisor.get_state(config).interrupts:
            return waiting[0]
        return str(out["messages"][-1].text)

    def _wait(self, run: dict, question) -> str:
        """Save the question and free the worker. The answer may take a day."""
        saved = self.table.get(keys.run(run["tenant"], run["id"]), f"QUESTION#{question.value['plan']}")
        ask = {k: saved[k] for k in ("summary", "facts", "plan")} | {"interrupt": question.id}
        self.runs.update(run, message(run["tenant"], run["conversation_id"], "assistant",
                                      f"{ask['summary']} Shall I go ahead?", question=ask["facts"]),
                         status="waiting_confirmation", question=ask)
        return "waiting_confirmation"

    def _faq(self, run: dict, text: str, config: dict) -> str:
        """General questions skip the agents: cheaper, faster, and cacheable.
        It is still the knowledge agent's job, so its off switch counts here."""
        tenant = run["tenant"]
        if is_off(self.table, tenant, "knowledge_agent"):
            return self._finish(run, TO_PERSON, person="agent_off", config=config)
        if hit := self.search.cached(tenant, text):
            self.table.write(event(tenant, run["id"], "step", "Found a ready answer", cache="hit"))
            return self._finish(run, hit["answer"], config=config, kind="faq", found=hit.get("found", []))
        self.table.write(event(tenant, run["id"], "step", "Searching the help centre", cache="miss"))
        questions = self._questions(run, text)
        hits = {q: self.search.find(tenant, q) for q in questions}
        known = [q for q in questions if self.checks.evidence(q, hits[q])]
        missing = [q for q in questions if q not in known]
        if not known:
            return self._finish(run, "I could not find that in our help centre, so a person will take over from here.",
                                person="no_evidence", config=config)
        articles = "\n\n".join(dict.fromkeys(h.cite() for q in known for h in hits[q]))
        if self.checks.untrusted(articles):
            return self._finish(run, TO_PERSON, person="untrusted_document", config=config)
        prompt = (f"You answer customers of {TENANTS[tenant].name}. Use only the articles. Answer "
                  f"{'in one to three sentences' if len(questions) == 1 else 'each question in one or two sentences'}. Put the exact title of the article in square brackets after each fact, such as "
                  f"[Topic: Section]."
                  + (f" The articles do not answer this, so say that you could not find it: {' '.join(missing)}" if missing else "")
                  + f"\nQUESTION: {text}\nARTICLES:\n{articles}")
        reply = str(self.models.model("specialist").invoke([HumanMessage(prompt)], traced(run)).text)
        if self.checks.answer_unsupported(reply, articles, []):
            return self._finish(run, TO_PERSON, person="answer_check", config=config)
        found = citations.articles(articles)
        if not missing:
            self.search.remember(tenant, text, reply, found)
        return self._finish(run, reply, config=config, kind="faq", found=found, unsolved=bool(missing))

    def _questions(self, run: dict, text: str) -> list[str]:
        """One search finds articles about one thing. So a message with several
        questions is split first, and each one gets its own search."""
        if not SEVERAL.search(text):
            return [text]
        prompt = ("Split this customer message into its separate questions. Write each one on its own line as a short, "
                  "complete question that makes sense alone. Keep the customer's meaning and add nothing. If it is only "
                  f"one question, write just that one.\nMESSAGE: {text}")
        lines = str(self.models.model("specialist").invoke([HumanMessage(prompt)], traced(run)).text).splitlines()
        return list(dict.fromkeys(q for x in lines if (q := re.sub(r"^\s*(?:[-*•]|\d+[.)])\s*", "", x).strip())))[:5] or [text]

    # ------------------------------------------------------------ context
    def _vault(self, run: dict) -> Vault:
        try:
            return Vault.open(self.table, run["tenant"], run["user_id"])
        except Exception:  # noqa: BLE001 - the chat must end cleanly without the order system
            log.warning("no customer data for run %s", run["id"])
            return Vault.empty()

    def _briefing(self, run: dict) -> str:
        """Memory and news the supervisor should know. Data, not instructions."""
        facts = [m["fact"] for m in self.table.query(keys.user(run["tenant"], run["user_id"]), "MEMORY#", 10)]
        rows = self.table.query(keys.conversation(run["tenant"], run["conversation_id"]), "MSG#", 30, newest_first=True)
        vault, news = self._vault(run), []
        for m in rows:                                  # also what was said while a person had the chat
            before = ("" if m["role"] == "update" else "A colleague told the customer: " if m["role"] == "staff"
                      else "The customer told a colleague: " if m.get("to_person") else None)
            if before is not None:
                news.append(before + vault.hide(hide_typed(m["text"])))
        news = news[:10]
        out = f"\nTheir saved preferences: {json.dumps(facts)}." if facts else ""
        return out + (f"\nUpdates since your last reply: {json.dumps(news)}." if news else "")

    def _evidence(self, run: dict) -> tuple[str, list[str]]:
        """What the tools really returned, in this run and the ones before it."""
        c = keys.conversation(run["tenant"], run["conversation_id"])
        vault = self._vault(run)
        said = [vault.hide(hide_typed(m["text"])) for m in self.table.query(c, "MSG#")]
        results = [e["data"]["result"] for e in self.table.query(keys.run(run["tenant"], run["id"]), "EV#")
                   if e["kind"] == "tool_result"]
        actions = [r for r in results if r.startswith(("DONE", "HANDED OVER"))] + [t for t in said if "refund" in t and "way" in t]
        return "\n".join([*said, *results, TENANTS[run["tenant"]].policy]), actions

    def _found(self, run: dict) -> list[dict]:
        """Every help article the search returned in this run, or that an earlier reply showed."""
        c = keys.conversation(run["tenant"], run["conversation_id"])
        now = [a for e in self.table.query(keys.run(run["tenant"], run["id"]), "EV#")
               if e["kind"] == "tool_result" and e["data"]["tool"] == "search_help"
               for a in citations.articles(e["data"]["result"])]
        return [*(a for m in self.table.query(c, "MSG#") for a in m.get("sources", [])), *now]

    # ------------------------------------------------------------ the end
    def _finish(self, run: dict, reply: str, *, person: str = "", config: dict | None = None,
                kind: str = "request", found: list[dict] | None = None, unsolved: bool = False) -> str:
        """Save the reply and close the run in one step, if we still own it."""
        tenant, cid = run["tenant"], run["conversation_id"]
        handed = person or next((e["data"].get("reason", "handoff") for e in self.table.query(
            keys.run(tenant, run["id"]), "EV#") if e["kind"] == "handoff"), "")
        state = "person" if handed else "resolved" if kind == "faq" else self.checks.resolution(run["input"], reply)
        if unsolved or (state == "person" and not handed and not PROMISED.search(reply)):
            state = "unsolved"                          # nobody was called: the page offers a person instead
        cited, sources = citations.check(reply, self._found(run) if found is None else found)
        sources = [{**s, **self.search.place(tenant, s["title"])} for s in sources]
        shown = self._vault(run).reveal(cited)          # the customer gets real values, not labels
        also: list[Put] = [message(tenant, cid, "assistant", shown, run_id=run["id"], sources=sources,
                                   offer_person=state == "unsolved")]
        if state == "person":
            also.append(ticket(tenant, cid, run["user_id"], handed or "not_resolved"))
        self.runs.update(run, *also, status="done", reply=shown, outcome=state)
        if config:                                      # answered without the agents: tell them for next time
            self.team.supervisor.update_state(config, {"messages": [
                HumanMessage(hide_typed(run["input"]), id=run["id"]), AIMessage(reply)]}, as_node="model")
        return "done"


def _unanswered(snapshot) -> list[ToolMessage]:
    """If an earlier run was cut off in the middle of a tool call, close that
    call. Model providers reject a history with open calls."""
    messages = snapshot.values.get("messages", [])
    answered = {m.tool_call_id for m in messages if m.type == "tool"}
    return [ToolMessage("This was interrupted and did not finish.", tool_call_id=c["id"], name=c["name"])
            for m in messages[-6:] if m.type == "ai" for c in m.tool_calls if c["id"] not in answered]
