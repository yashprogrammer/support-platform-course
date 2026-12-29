"""A decision model answers a typed question with a typed answer.

    Noul    "is this risky?"             a probability from 0 to 1
    Choice  "attack, request or faq?"    a label, and a probability per label

So our code compares a number instead of reading prose. `BaseDecisionModel` is
LangChain's interface for this. OpenAI's Decisions API has its own class there.
The class below lets any chat model answer the same questions: our backup.
"""
from __future__ import annotations

import json
from typing import Any

from langchain_core.decisions import BaseDecisionModel, ChoiceAnswer, ClassifierResponse, NoulAnswer
from langchain_core.messages import BaseMessage
from pydantic import BaseModel, Field


def as_text(state: Any) -> str:
    """Messages, dicts or text as one readable string."""
    if isinstance(state, str):
        return state
    if isinstance(state, list):
        return "\n".join(f"{m.type}: {m.content}" if isinstance(m, BaseMessage) else str(m) for m in state)
    if isinstance(state, dict):
        return json.dumps({k: as_text(v) if isinstance(v, list) else v for k, v in state.items()}, default=str)
    return str(state)


class _NoulOut(BaseModel):
    """Your answer to a yes/no question."""
    probability_yes: float = Field(ge=0, le=1, description="0 = surely no, 1 = surely yes")
    reason: str = Field(description="one short sentence")


class _ChoiceOut(BaseModel):
    """Your answer to a multiple-choice question."""
    label: str = Field(description="exactly one of the allowed labels")
    confidence: float = Field(ge=0, le=1)
    reason: str = Field(description="one short sentence")


class ChatDecisionModel(BaseDecisionModel):
    """Any chat model as a decision model, through structured output."""

    llm: Any = None                      # a ready chat model
    form: dict = {}                      # how to force the answer's form, if the default is not strict enough

    @property
    def _provider(self) -> str:
        return "chat-structured-output"

    def _classify(self, state, questions) -> ClassifierResponse:
        text, answers = as_text(state), {}
        for name, q in questions.items():
            if q.type == "noul":
                out = self.llm.with_structured_output(_NoulOut, **self.form).invoke(
                    f"Question: {q.instructions}\nCriteria: {q.criteria}\nInput:\n{text}")
                answers[name] = NoulAnswer(type="noul", noul=out.probability_yes)
            elif q.type == "choice":
                out = self.llm.with_structured_output(_ChoiceOut, **self.form).invoke(
                    f"Question: {q.instructions}\nLabels: {json.dumps(q.criteria)}\nInput:\n{text}")
                answers[name] = choice_answer(list(q.criteria), out.label, out.confidence)
            else:
                raise ValueError(f"Unsupported question type: {q.type}")
        return ClassifierResponse(model=self.model, answers=answers)


def choice_answer(labels: list[str], label: str, confidence: float) -> ChoiceAnswer:
    """Spread the leftover probability over the other labels. An unknown label
    is an error, so the check that asked takes its careful answer."""
    if label not in labels:
        raise ValueError(f"Decision model answered {label!r}, not one of {labels}")
    rest = (1 - confidence) / max(len(labels) - 1, 1)
    return ChoiceAnswer(type="choice", choice=label, confidence=confidence,
                        probabilities={x: (confidence if x == label else rest) for x in labels})
