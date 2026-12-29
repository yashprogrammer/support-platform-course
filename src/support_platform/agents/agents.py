"""The four agents.

    supervisor ─┬─ order_agent       looks up and changes pending orders
                ├─ refund_agent      cancels, returns, exchanges
                └─ knowledge_agent   answers from the help centre

An agent is a prompt plus a short list of tools. The supervisor's tools are
the other agents: it gives one of them a task and gets a short report back.
"""
from __future__ import annotations

from langchain.agents import create_agent
from langchain.agents.middleware import ModelCallLimitMiddleware
from langchain.tools import ToolRuntime, tool

from ..core.config import SHOP
from .tools import Desk, shop_tools

TEAM = {
    "order_agent": ("Questions about orders and parcels, the options, prices and stock of products in the catalog, "
                    "and changes to a PENDING order: items, address or payment method. Also the default address."),
    "refund_agent": ("Everything that sends money back: cancel a pending order, return or "
                     "exchange a delivered order."),
    "knowledge_agent": ("Searches the shop's help documents: rules and services, and guides such as how to build, "
                        "use or clean a product, technical details, sizes, spare parts and delivery times. Not "
                        "needed before a change: the other agents already know the rules."),
}
CHANGES = """Find the customer with find_customer first. Look things up before you change them.
If your task says that the customer agreed, make the change now and don't ask again. If it does not
say so, change nothing and report the exact details, so that they can be asked. Work out every sum or price difference with calculate.
For a price difference use the order's own payment method, unless the customer chose another."""
JOBS = {
    "supervisor": """You lead a small support team. You own the conversation with the customer.
Before anything about an order, ask for the customer's full name and zip code, unless you know them.
Hand each piece of work to the right agent, one at a time, and give it every detail the customer
gave: their name and zip code or email, order numbers, item names, reasons, payment choice. For
several requests, finish one before the next. Then tell the customer what happened in a few friendly sentences.
Before anything is changed, tell the customer exactly what will change and ask for their yes. After their
yes, send the whole change to the agent and write "the customer agreed" in the task. Ask other questions only if no agent can look the detail up.
Never ask for an order number: the agents can see all orders of a customer. Never ask how to
pay or refund: the agents use the order's own payment method unless the customer chose another.
Only say something was done if an agent reported DONE. Never invent amounts, dates or rules.
Keep article titles in square brackets, such as [Topic: Section], right after the fact they belong to.
The catalog and the help documents hold different facts. If one of them does not have the answer to a
question about a product, ask the agent for the other one before you tell the customer that you don't know.""",
    "order_agent": f"""You look up orders and change pending ones. {CHANGES}
Collect all items first, because an order's items can be changed only once.
Finish with a short factual report.""",
    "refund_agent": f"""You handle cancellations, returns and exchanges. {CHANGES}
Refunds go to the original payment method unless the customer picked a gift card on their account.
If a tool answers NOT POSSIBLE, explain why and stop. Finish with a short factual report.""",
    "knowledge_agent": """You answer questions using search_help only. Search once for each separate
question, with a short, general question such as "Do you ship abroad?". Use the articles'
own facts and numbers. Put the exact title of the article in square brackets after each fact, such
as [Topic: Section].""",
    # Not in the team: everything in one agent, for the comparison in the evaluation.
    "support_agent": """You own the conversation with the customer, and you do everything yourself.
Before anything about an order, ask for the customer's full name and zip code, unless you know them.
Then find the customer with find_customer, and look things up before you change them. Never ask for an
order number: you can see all orders of a customer. Before anything is changed, tell the customer
exactly what will change and ask for their yes. Work out every sum or price difference with calculate.
Refunds and price differences use the order's own payment method unless the customer chose another.
Collect all items first, because an order's items can be changed only once.
Only say something was done if a tool answered DONE. If it answered NOT POSSIBLE, explain why.
For questions about the shop use search_help, once for each question. Put the exact title of the article
in square brackets after each fact, such as [Topic: Section].""",
}
READING = ("find_customer", "get_order_details", "find_products", "get_product_details", "track_parcel", "calculate")
TOOLSETS = {
    "order_agent": (*READING, "modify_pending_order_items", "modify_pending_order_payment",
                    "modify_pending_order_address", "modify_user_address"),
    "refund_agent": (*READING, "cancel_pending_order", "return_delivered_order_items",
                     "exchange_delivered_order_items"),
    "knowledge_agent": ("search_help",),
}


def _agent(name: str, job: str, model, tools: list, rules: bool = True):
    policy = f"\n\n# Shop rules\n\n{(SHOP / 'policy.md').read_text()}" if rules else ""
    return create_agent(model, tools=tools, name=name,
                        system_prompt=f"You are the {name.replace('_', ' ')} of Everyday Store.\n{job}{policy}",
                        middleware=[ModelCallLimitMiddleware(run_limit=16, exit_behavior="end")])


def make_team(desk: Desk, model):
    """The supervisor. The other three are behind its tools."""
    tools = shop_tools(desk)

    def ask(name: str):
        agent = _agent(name, JOBS[name], model, [tools[t] for t in TOOLSETS[name]], rules=name != "knowledge_agent")

        @tool(f"ask_{name}", description=TEAM[name])
        def delegate(request: str, runtime: ToolRuntime) -> str:
            said = next((str(m.content) for m in reversed(runtime.state["messages"]) if m.type == "human"), "")
            out = agent.invoke({"messages": [("user", f"The customer wrote: {said}\n\nYour task: {request}")]})["messages"]
            desk.tokens += sum((m.usage_metadata or {}).get("total_tokens", 0) for m in out if m.type == "ai")
            return out[-1].text                          # only the report comes back
        return delegate

    return _agent("supervisor", JOBS["supervisor"], model, [ask(n) for n in TEAM])


def make_one_agent(desk: Desk, model):
    """All tools and all rules in one agent. We keep it to compare: did the split help?"""
    return _agent("support_agent", JOBS["support_agent"], model, list(shop_tools(desk).values()))
