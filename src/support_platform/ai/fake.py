"""An offline stand-in for the language model: no key, no cost, no surprises.

It reads the customer's words with patterns and picks a tool. It is
NOT intelligent. It proves the plumbing around a model, never the quality of one.
"""
from __future__ import annotations

import json
import re
from uuid import uuid4

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

ORDER = r"#W\d{7}"
MONEY_BACK = r"refund|return|cancel|send (it |them )?back|money back|broken|damaged"


class FakeSupportModel(BaseChatModel):
    name: str = "fake"
    tools: list[str] = []
    disable_streaming: bool = True

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(self, tools, **kwargs):
        return self.model_copy(update={"tools": [t.name for t in tools]})

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        turn = []                                    # this turn: from the last human message on
        for m in reversed(messages):
            turn.insert(0, m)
            if m.type == "human":
                break
        known = {m.name: m.content for m in messages if m.type == "tool"}
        step = self._next(turn[0].content, [(m.name, m.content) for m in turn if m.type == "tool"], known, messages[0].content)
        reply = AIMessage(step) if isinstance(step, str) else AIMessage(
            "", tool_calls=[{"name": step[0], "args": step[1], "id": f"call_{uuid4().hex[:12]}"}])
        size = sum(len(str(m.content)) for m in messages) // 4
        reply.usage_metadata = {"input_tokens": size, "output_tokens": 40, "total_tokens": size + 40}
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def _next(self, said, results, known, instructions):
        low, oid = said.lower(), re.search(ORDER, said)
        who, zip_code = re.search(r"(?:I am|I'm|name is) (\w+ \w+)", said), re.search(r"\b\d{5}\b", said)
        if results and results[-1][1].startswith("DONE: "):
            return f"All done. {results[-1][1].removeprefix('DONE: ')}"
        if results and results[-1][1].startswith("NOT "):
            return f"I am sorry. {results[-1][1].removeprefix('NOT POSSIBLE: ')}"
        if who and zip_code and "find_customer" not in dict(results):
            return "find_customer", {"name": who.group(1), "zip": zip_code.group(0)}
        about_order = oid or re.search(r"\bmy\b.*order|order.*\bmy\b", low)
        if about_order and "find_customer" not in known:
            return "Of course. Please tell me your full name and your zip code first."
        if oid and "get_order_details" not in dict(results):
            return "get_order_details", {"order_id": oid.group(0)}
        if results and results[-1][0] == "get_order_details":
            return self._with_order(low, json.loads(results[-1][1]))
        if about_order or (who and zip_code):
            found = json.loads(known["find_customer"])
            return f"Your orders are {', '.join(found[0]['orders'])}." if len(found) == 1 else "I could not find that customer."
        return _closest_section(said, instructions)

    def _with_order(self, low, order):
        oid = order["order_id"]
        if "cancel" in low:
            return "cancel_pending_order", {"order_id": oid, "reason": "ordered by mistake" if "mistake" in low else "no longer needed"}
        if re.search(MONEY_BACK, low):
            named = [i for i in order["items"] if i["name"].lower().rstrip("s") in low] or order["items"]
            return "return_delivered_order_items", {
                "order_id": oid, "item_ids": [i["item_id"] for i in named], "amount": round(sum(i["price"] for i in named), 2),
                "payment_method_id": order["payment_history"][0]["payment_method_id"]}
        items = ", ".join(f"{i['name']} (${i['price']:.2f})" for i in order["items"])
        return f"Order {oid} is {order['status']}. It contains {items}."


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
