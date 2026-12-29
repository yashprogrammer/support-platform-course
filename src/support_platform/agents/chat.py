"""One conversation: what the model gets to see, and what the page shows."""
from __future__ import annotations

import uuid
from dataclasses import dataclass

from ..ai.models import make_model
from ..core import tracing
from ..core.config import SHOP, Settings

PROMPT = """You are the support assistant of Everyday Store, an online shop.
Be friendly and brief. Always give the customer a clear, helpful answer.

# Help articles

{articles}"""


def system_prompt() -> str:
    """Our instructions and every help article, sent again with every message."""
    return PROMPT.format(articles="\n\n".join(p.read_text() for p in sorted((SHOP / "docs").glob("*.md"))))


@dataclass
class Reply:
    text: str
    tokens: int = 0                                     # what this answer used


class Chat:
    """The model remembers nothing. We send the whole conversation every time."""

    def __init__(self, cfg: Settings, model=None):
        self.model = model or make_model(cfg.model, cfg)
        self.id, self.messages = uuid.uuid4().hex, []
        tracing.turn_on(cfg.trace)

    def say(self, text: str) -> Reply:
        question = {"role": "user", "content": text}
        answer = self.model.invoke([{"role": "system", "content": system_prompt()}, *self.messages, question],
                                   tracing.traced(self.id))
        self.messages += [question, {"role": "assistant", "content": answer.text}]
        return Reply(answer.text, (answer.usage_metadata or {}).get("total_tokens", 0))
