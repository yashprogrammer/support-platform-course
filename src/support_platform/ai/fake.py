"""An offline stand-in for the language model: no key, no cost, no surprises.

It reads the customer's words with patterns and picks a tool, which is enough
to run the whole platform on a laptop and in CI. It is NOT intelligent. It
proves the plumbing around a model, never the quality of one.

    fake        works          fake-b      works (the other side of an A/B test)
    fake-down   always fails   (to test the fallback)
"""
from __future__ import annotations

import json
import re

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from ..core.keys import new_id

ORDER = r"#W\d{7}"
MONEY_BACK = r"refund|return|cancel|send (it |them )?back|money back|exchange|broken|damaged"
PARCEL = r"courier|parcel|driver|tracking"
GENERAL = r"polic|how (long|much|do|does|can)|deliver(y|ies)? (time|cost)|shipping|warranty|gift cards?|opening hours"


class FakeSupportModel(BaseChatModel):
    name: str = "fake"
    tools: list[str] = []
    disable_streaming: bool = True

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(self, tools, **kwargs):
        return self.model_copy(update={"tools": [getattr(t, "name", None) or t["function"]["name"] for t in tools]})

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        if self.name == "fake-down":
            raise ConnectionError("fake-down never answers")
        turn = []                                    # this turn: from the last human message on
        for m in reversed(messages):
            turn.insert(0, m)
            if m.type == "human":
                break
        said = str(turn[0].content)
        results = [(m.name, str(m.content)) for m in turn if m.type == "tool"]
        step = self._next(said, results, messages)
        reply = AIMessage(step) if isinstance(step, str) else AIMessage(
            "", tool_calls=[{"name": step[0], "args": step[1], "id": new_id("call")}])
        size = sum(len(str(m.content)) for m in messages) // 4
        reply.usage_metadata = {"input_tokens": size, "output_tokens": 40, "total_tokens": size + 40}
        return ChatResult(generations=[ChatGeneration(message=reply)])

    def _next(self, said, results, messages):
        if "ask_refund_agent" in self.tools:
            return self._supervisor(said, results)
        if "search_help" in self.tools:
            return self._knowledge(said, results)
        if "cancel_pending_order" in self.tools:
            return self._refund(said, results)
        if "modify_user_address" in self.tools:
            return self._order(said, results)
        return self._write_answer(said)              # no tools: write from the articles given

    # ------------------------------------------------------------ supervisor
    def _supervisor(self, said, results):
        low = said.lower()
        if said.startswith("[The last reply was not sent"):
            return "I could not confirm every detail, so I would rather not guess. A person will take over from here."
        if results:
            return _friendly(results[-1][1])
        if m := re.search(r"remember (?:that )?(.+)", said, re.I):
            return "remember_preference", {"fact": m.group(1).strip(" .")}
        if re.search(r"\b(human|real person|talk to a person)\b", low):
            return "transfer_to_human", {"reason": "the customer asked for a person"}
        if re.search(MONEY_BACK, low) and (re.search(ORDER, said) or re.search(r"\bmy\b|\bi\b", low)):
            return "ask_refund_agent", {"request": said}
        if re.search(GENERAL, low):
            return "ask_knowledge_agent", {"request": said}
        if re.search(ORDER, said) or re.search(r"order|address|profile|product|payment|parcel", low):
            return "ask_order_agent", {"request": said}
        return "Hello! I can help with orders, returns, refunds and questions about the shop. What do you need?"

    # ------------------------------------------------------------ specialists
    def _knowledge(self, said, results):
        if not results:
            q = re.search(r"wrote: (.+?)\n", said)
            return "search_help", {"query": q.group(1) if q else said}
        return _first_article(results[-1][1])

    def _refund(self, said, results):
        done = dict(results)
        if results and results[-1][1].startswith("NEEDS APPROVAL"):
            pid = re.search(r"proposal_id=(\w+)", results[-1][1]).group(1)
            return "request_refund_approval", {"proposal_id": pid}
        if results and re.match(r"DONE|DENIED|NOT |UNAVAILABLE", results[-1][1]):
            return results[-1][1]
        if "track_parcel" not in done and re.search(PARCEL, said.lower()):
            return "track_parcel", {"order_id": re.search(ORDER, said).group(0)}
        if "get_order_details" not in done:
            m = re.search(ORDER, said)
            return ("get_order_details", {"order_id": m.group(0)}) if m else (
                "Which order is this about? Please send me the order number.")
        order = json.loads(done["get_order_details"])
        oid = order["order_id"]
        if re.search(r"cancel", said.lower()):
            why = "ordered by mistake" if "mistake" in said.lower() else "no longer needed"
            return "cancel_pending_order", {"order_id": oid, "reason": why}
        named = [i for i in order["items"] if i["name"].lower().rstrip("s") in said.lower()]
        card = re.search(r"gift_card_\d+", said)
        return "return_delivered_order_items", {
            "order_id": oid, "item_ids": [i["item_id"] for i in named or order["items"]],
            "payment_method_id": card.group(0) if card else order["payment_history"][0]["payment_method_id"]}

    def _order(self, said, results):
        if results and re.match(r"DONE|DENIED|NOT |UNAVAILABLE", results[-1][1]):
            return results[-1][1]
        if results and results[-1][0] == "track_parcel":
            return _parcel(results[-1][1])
        if results:
            data = json.loads(results[-1][1])
            if "items" in data:
                items = ", ".join(f"{i['name']} (${i['price']:.2f})" for i in data["items"])
                return f"Order {data['order_id']} is {data['status']}. It contains {items}."
            return f"Your orders are {', '.join(data['orders'])}."
        new = re.search(r"(?:to|:) (\d+ [\w ]+?), ([\w ]+), ([A-Z]{2}),? (\d{5})", said)
        oid = re.search(ORDER, said)
        if new and "address" in said.lower():
            where = {"address1": new.group(1), "address2": "", "city": new.group(2),
                     "state": new.group(3), "country": "USA", "zip": new.group(4)}
            return (("modify_pending_order_address", {"order_id": oid.group(0), **where}) if oid
                    else ("modify_user_address", where))
        if oid and re.search(PARCEL, said.lower()):
            return "track_parcel", {"order_id": oid.group(0)}
        return ("get_order_details", {"order_id": oid.group(0)}) if oid else ("get_my_profile", {})

    def _write_answer(self, said):
        if said.startswith("Split this customer message"):
            return re.sub(r"\?\s*", "?\n", said.split("MESSAGE:", 1)[1].strip())
        return _first_article(said.split("ARTICLES:", 1)[-1])


def _parcel(text: str) -> str:
    if text.startswith("REMOVED"):
        return "The courier's message was not safe to use, so I left it out. I can still check the order itself."
    lines = [x.rstrip(".") for x in text.splitlines() if x and not x.startswith(("<", "</"))]
    return f"The courier says: {'. '.join(lines)}."


def _first_article(text: str) -> str:
    if text.startswith(("NOT ENOUGH", "REMOVED")):
        return "I could not find that in our help centre. A person will take over from here."
    m = re.search(r"\[(.+?)\]\n(.+?)(?=\n\n|\n</|\Z)", text, re.S)
    return f"{m.group(2).strip()} [{m.group(1)}]" if m else text[:400]


def _friendly(report: str) -> str:
    if report.startswith("DONE: a person has been asked"):
        return "This needs a quick check by a person. I have asked them to approve it, and you will hear back in this chat."
    if report.startswith("HANDED OVER"):
        return "I have asked a person to take over. They will write to you in this chat."
    for start, say in (("DONE: ", "All done. "), ("DENIED: ", "I am sorry, I cannot do that. "),
                       ("NOT POSSIBLE: ", "I am sorry, that is not possible. "),
                       ("NOT DONE: ", "Okay, I have not changed anything. "),
                       ("NEEDS A PERSON: ", "A person will take over from here. "),
                       ("UNAVAILABLE: ", "I am sorry, one of our systems is down. A person will take over from here. ")):
        if report.startswith(start):
            rest = report.removeprefix(start).split(" Do not")[0].split(" do not")[0]
            return say + ("" if start in ("NOT DONE: ", "UNAVAILABLE: ", "NEEDS A PERSON: ") else rest)
    return report
