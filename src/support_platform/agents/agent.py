"""The support agent: a model, instructions and tools.

`create_agent` runs the loop that lesson 02 writes by hand: ask the model, run
the tools it asks for, show it the results, and repeat until it answers.
"""
from __future__ import annotations

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware

from ..core.config import SHOP
from .tools import Desk, shop_tools

JOB = """You are the support agent of Everyday Store, an online shop. Be friendly and brief.

- A question about the shop: just answer it, you don't need to know who is asking.
- Anything about an order: ask for the customer's full name and zip code, then use find_customer.
  Look everything else up yourself. Never ask for an order number: find_customer shows all their orders.
- Before a cancellation or a return, tell the customer exactly what will change and ask for their yes.
- Only say something was done if a tool answered DONE. If it answered NOT POSSIBLE, explain why.
- Refunds go to the order's own payment method unless the customer picked a gift card on their account.
- Questions about the shop: use search_help once for each question, with a short, general question such as
  "Do you ship abroad?". Use the articles' own facts. Put the exact title of the article in square brackets
  after each fact, such as [Topic: Section].

# Shop rules

{policy}"""


def instructions() -> str:
    text = JOB.format(policy=(SHOP / "policy.md").read_text())
    return text


def make_agent(desk: Desk, model):
    return create_agent(model, tools=list(shop_tools(desk).values()), system_prompt=instructions(),
                        middleware=[ModelCallLimitMiddleware(run_limit=16, exit_behavior="end")])
