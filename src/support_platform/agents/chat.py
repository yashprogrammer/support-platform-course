"""One conversation: what the model gets to see, and what the page shows."""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from ..ai.models import make_model
from ..core import tracing
from ..core.config import Settings
from ..shop.store import Store
from .agent import make_agent
from .tools import Desk


@dataclass
class Reply:
    text: str
    tokens: int = 0                                     # what this answer used
    steps: list[dict] = field(default_factory=list)     # the tools the agent called


class Chat:
    """The agent remembers nothing. We send the whole conversation every time,
    with the tools it called and what they answered."""

    def __init__(self, cfg: Settings, store: Store, model=None):
        self.desk = Desk(store)
        self.agent = make_agent(self.desk, model or make_model(cfg.model, cfg))
        self.id, self.messages = uuid.uuid4().hex, []
        tracing.turn_on(cfg.trace)

    def say(self, text: str) -> Reply:
        before, steps = len(self.messages) + 1, len(self.desk.log)
        self.messages = self.agent.invoke({"messages": [*self.messages, ("user", text)]}, tracing.traced(self.id))["messages"]
        new = self.messages[before:]
        tokens = sum((m.usage_metadata or {}).get("total_tokens", 0) for m in new if m.type == "ai")
        return Reply(new[-1].text, tokens, self.desk.log[steps:])
