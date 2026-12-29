"""One customer message, from start to finish: the supervisor and its team
answer it, and the answer is saved."""
from __future__ import annotations

import json
import logging

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.types import Command

from ..core import keys
from ..core.journal import message
from ..core.ports import Table
from ..core.tracing import traced
from ..knowledge import citations
from ..knowledge.search import Search
from ..security.identity import Handoff, Identity
from ..security.switches import AgentOff
from .agents import Acting, Team
from .runs import Runs, ticket

log = logging.getLogger(__name__)
TO_PERSON = "I want to get this right, so a person will take over from here. They will reply in this chat."
SORRY = "Something went wrong on our side. Please try again."


class Engine:
    def __init__(self, table: Table, runs: Runs, team: Team, search: Search, identity: Identity):
        self.table, self.runs, self.team, self.search, self.identity = table, runs, team, search, identity

    # ------------------------------------------------------------ the API calls this
    def work(self, tenant: str, run_id: str) -> str:
        """Do as much of the run as possible. Returns its new status."""
        run = self.runs.get(tenant, run_id)
        log.info("message from %s: %s", run["user_id"], run["input"])
        try:
            return self._advance(run)
        except AgentOff as e:
            log.warning("run %s: %s is switched off", run_id, e)
            return self._finish(run, TO_PERSON, person="agent_off")
        except Exception:
            log.exception("run %s failed", run_id)
            return self._finish(run, SORRY)

    # ------------------------------------------------------------ the flow
    def _advance(self, run: dict) -> str:
        config = {"configurable": {"thread_id": f"{run['tenant']}/{run['conversation_id']}"},
                  "recursion_limit": 60, **traced(run)}
        text = run["input"]
        snapshot = self.team.supervisor.get_state(config)
        if "answer" not in run:
            step = {"messages": [*_unanswered(snapshot), HumanMessage(text, id=run["id"])]}
        else:
            step = Command(resume={run["answer"]["interrupt"]: run["answer"]})
        context = Acting(self.identity.sign_handoff(Handoff(
            run["tenant"], run["user_id"], "supervisor", run["id"], run["conversation_id"])),
            self._briefing(run))
        reply = self._run_team(step, config, context, snapshot)
        if not isinstance(reply, str):
            return self._wait(run, reply)
        return self._finish(run, reply)

    def _run_team(self, step, config, context, snapshot):
        """Returns the reply, or the open question if the team needs a yes."""
        out = self.team.supervisor.invoke(step, config, context=context, durability="sync")
        if waiting := self.team.supervisor.get_state(config).interrupts:
            return waiting[0]
        return str(out["messages"][-1].text)

    def _wait(self, run: dict, question) -> str:
        """Save the question. The answer may take a day."""
        saved = self.table.get(keys.run(run["tenant"], run["id"]), f"QUESTION#{question.value['plan']}")
        ask = {k: saved[k] for k in ("summary", "facts", "plan")} | {"interrupt": question.id}
        self.runs.update(run, message(run["tenant"], run["conversation_id"], "assistant",
                                      f"{ask['summary']} Shall I go ahead?", question=ask["facts"]),
                         status="waiting_confirmation", question=ask)
        return "waiting_confirmation"

    # ------------------------------------------------------------ context

    def _briefing(self, run: dict) -> str:
        """News the supervisor should know. Data, not instructions."""
        rows = self.table.query(keys.conversation(run["tenant"], run["conversation_id"]), "MSG#", 30, newest_first=True)
        news = []
        for m in rows:                                  # also what was said while a person had the chat
            before = ("" if m["role"] == "update" else "A colleague told the customer: " if m["role"] == "staff"
                      else "The customer told a colleague: " if m.get("to_person") else None)
            if before is not None:
                news.append(before + m["text"])
        news = news[:10]
        out = ""
        return out + (f"\nUpdates since your last reply: {json.dumps(news)}." if news else "")


    def _found(self, run: dict) -> list[dict]:
        """Every help article the search returned in this run, or that an earlier reply showed."""
        c = keys.conversation(run["tenant"], run["conversation_id"])
        now = [a for e in self.table.query(keys.run(run["tenant"], run["id"]), "EV#")
               if e["kind"] == "tool_result" and e["data"]["tool"] == "search_help"
               for a in citations.articles(e["data"]["result"])]
        return [*(a for m in self.table.query(c, "MSG#") for a in m.get("sources", [])), *now]

    # ------------------------------------------------------------ the end
    def _finish(self, run: dict, reply: str, *, person: str = "") -> str:
        """Save the reply and close the run in one step."""
        tenant, cid = run["tenant"], run["conversation_id"]
        handed = person or next((e["data"].get("reason", "handoff") for e in self.table.query(
            keys.run(tenant, run["id"]), "EV#") if e["kind"] == "handoff"), "")
        state = "person" if handed else "answered"
        cited, sources = citations.check(reply, self._found(run))
        also = [message(tenant, cid, "assistant", cited, run_id=run["id"], sources=sources)]
        if state == "person":
            also.append(ticket(tenant, cid, run["user_id"], handed or "not_resolved"))
        self.runs.update(run, *also, status="done", reply=cited, outcome=state)
        return "done"


def _unanswered(snapshot) -> list[ToolMessage]:
    """If an earlier run was cut off in the middle of a tool call, close that
    call. Model providers reject a history with open calls."""
    messages = snapshot.values.get("messages", [])
    answered = {m.tool_call_id for m in messages if m.type == "tool"}
    return [ToolMessage("This was interrupted and did not finish.", tool_call_id=c["id"], name=c["name"])
            for m in messages[-6:] if m.type == "ai" for c in m.tool_calls if c["id"] not in answered]
