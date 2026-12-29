"""An offline stand-in for the language model: no key, no cost, no surprises.

It finds the help section that shares the most words with the question. It is
NOT intelligent. It proves the plumbing around a model, never the quality of one.
"""
from __future__ import annotations

import re

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult


class FakeSupportModel(BaseChatModel):
    name: str = "fake"
    disable_streaming: bool = True

    @property
    def _llm_type(self) -> str:
        return "fake"

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        reply = AIMessage(_closest_section(messages[-1].content, messages[0].content))
        size = sum(len(str(m.content)) for m in messages) // 4
        reply.usage_metadata = {"input_tokens": size, "output_tokens": 40, "total_tokens": size + 40}
        return ChatResult(generations=[ChatGeneration(message=reply)])


def _closest_section(question: str, instructions: str) -> str:
    """The section with the most words of the question. A rare word counts more than a common one."""
    skip = {"does", "what", "your", "long", "have", "with", "this", "that", "when", "where", "much", "many", "last"}
    words = {w.rstrip("s") for w in re.findall(r"[a-z]{4,}", question.lower()) if w not in skip}
    parts = re.split(r"^## ", instructions.partition("# Help articles")[2], flags=re.M)[1:]
    sections = [p.split("\n# ")[0] for p in parts]               # without the title of the next article
    common = {w: sum(w in s.lower() for s in sections) for w in words}
    overlap = [sum(1 / common[w] for w in words if w in s.lower()) for s in sections]
    if not any(overlap):
        return "Hello! I can help with questions about the shop. What would you like to know?"
    return sections[overlap.index(max(overlap))].partition("\n")[2].strip()
