"""One customer message, from start to finish: the supervisor and its team
answer it, and the answer is saved."""
from __future__ import annotations

import logging

from langchain_core.messages import HumanMessage, ToolMessage

from ..core import keys
from ..core.journal import message
from ..core.ports import Table
from ..core.tracing import traced
from ..knowledge import citations
from ..knowledge.search import Search
from ..security.identity import Handoff, Identity
from ..security.switches import AgentOff
from .agents import Acting, Team
from .runs import Runs

log = logging.getLogger(__name__)
SORRY = "Something went wrong on our side. Please try again."


class Engine:
    def __init__(self, table: Table, runs: Runs, team: Team, search: Search, identity: Identity):
        self.table, self.runs, self.team, self.search, self.identity = table, runs, team, search, identity

    # ------------------------------------------------------------ the API calls this
    def work(self, tenant: str, run_id: str) -> str:
        """Answer one message. Returns the run's new status."""
        run = self.runs.get(tenant, run_id)
        log.info("message from %s: %s", run["user_id"], run["input"])
        try:
            return self._advance(run)
        except AgentOff as e:
            log.warning("run %s: %s is switched off", run_id, e)
            return self._finish(run, "This service is switched off at the moment. Please try again later.")
        except Exception:
            log.exception("run %s failed", run_id)
            return self._finish(run, SORRY)

    # ------------------------------------------------------------ the flow
    def _advance(self, run: dict) -> str:
        config = {"configurable": {"thread_id": f"{run['tenant']}/{run['conversation_id']}"},
                  "recursion_limit": 60, **traced(run)}
        text = run["input"]
        snapshot = self.team.supervisor.get_state(config)
        step = {"messages": [*_unanswered(snapshot), HumanMessage(text, id=run["id"])]}
        context = Acting(self.identity.sign_handoff(Handoff(
            run["tenant"], run["user_id"], "supervisor", run["id"], run["conversation_id"])))
        reply = self._run_team(step, config, context, snapshot)
        return self._finish(run, reply)

    def _run_team(self, step, config, context, snapshot):
        out = self.team.supervisor.invoke(step, config, context=context, durability="sync")
        return str(out["messages"][-1].text)


    # ------------------------------------------------------------ context


    def _found(self, run: dict) -> list[dict]:
        """Every help article the search returned in this run, or that an earlier reply showed."""
        c = keys.conversation(run["tenant"], run["conversation_id"])
        now = [a for e in self.table.query(keys.run(run["tenant"], run["id"]), "EV#")
               if e["kind"] == "tool_result" and e["data"]["tool"] == "search_help"
               for a in citations.articles(e["data"]["result"])]
        return [*(a for m in self.table.query(c, "MSG#") for a in m.get("sources", [])), *now]

    # ------------------------------------------------------------ the end
    def _finish(self, run: dict, reply: str) -> str:
        """Save the reply and close the run in one step."""
        tenant, cid = run["tenant"], run["conversation_id"]
        cited, sources = citations.check(reply, self._found(run))
        self.runs.update(run, message(tenant, cid, "assistant", cited, run_id=run["id"], sources=sources),
                         status="done", reply=cited)
        return "done"


def _unanswered(snapshot) -> list[ToolMessage]:
    """If an earlier run was cut off in the middle of a tool call, close that
    call. Model providers reject a history with open calls."""
    messages = snapshot.values.get("messages", [])
    answered = {m.tool_call_id for m in messages if m.type == "tool"}
    return [ToolMessage("This was interrupted and did not finish.", tool_call_id=c["id"], name=c["name"])
            for m in messages[-6:] if m.type == "ai" for c in m.tool_calls if c["id"] not in answered]
