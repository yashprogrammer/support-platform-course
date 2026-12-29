"""One conversation: what the model gets to see, and what the page shows."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from ..ai.models import make_model
from ..core import tracing
from ..core.config import Settings
from ..integrations.courier import Courier
from ..knowledge import citations
from ..knowledge.search import Search, build_search
from ..shop.store import Store
from .agents import make_team
from .tools import Desk


@dataclass
class Reply:
    text: str
    tokens: int = 0                                     # what this answer used
    steps: list[dict] = field(default_factory=list)     # the tools the agent called
    sources: list[dict] = field(default_factory=list)   # the articles behind the answer


class Chat:
    """The agent remembers nothing. We send the whole conversation every time,
    with the tools it called and what they answered."""

    def __init__(self, cfg: Settings, store: Store, search: Search | None = None, model=None, make=make_team):
        self.desk = Desk(store, search or build_search(cfg), Courier(cfg.courier_mcp_url, cfg.courier_mcp_key))
        self.agent = make(self.desk, model or make_model(cfg.model, cfg))
        self.id, self.messages = uuid.uuid4().hex, []
        tracing.turn_on(cfg.trace)

    def say(self, text: str) -> Reply:
        before, steps = len(self.messages) + 1, len(self.desk.log)
        self.messages = self.agent.invoke({"messages": [*self.messages, ("user", text)]}, tracing.traced(self.id))["messages"]
        new = self.messages[before:]
        tokens = sum((m.usage_metadata or {}).get("total_tokens", 0) for m in new if m.type == "ai")
        tokens += self.desk.take_tokens()               # what the other agents used
        answer, sources = citations.check(new[-1].text, self.desk.found)
        return Reply(answer, tokens, self.desk.log[steps:], sources)
