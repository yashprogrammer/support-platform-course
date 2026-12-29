"""Multi-tenant customer support, run by agents, controlled by code.

    ports.py       the few things we need from a database and a queue
    adapters/      SQLite (laptop) and DynamoDB + SQS (AWS) behind those ports
    identity.py    who is asking: signed tokens, signed agent handoffs
    shop.py        orders and the rules for changing them (pure functions)
    gate.py        Cedar policies: allow or deny, outside the agents
    toolgate.py    the only door to a tool: every check happens here
    payments.py    outbox events and the payment worker
    outside.py     tools of other companies, over MCP: courier.py and mail.py
    approvals.py   a person decides, hours or days later
    runs.py        crash-safe agent runs: leases, fencing, recovery
    search.py      help documents: versions, search, re-ranking, FAQ cache
    models.py      the model gateway: fallback, A/B, budgets
    checks.py      the seven decision checks
    agents.py      supervisor + order, refund and knowledge agents
    engine.py      one customer message, from start to finish
    api.py         HTTP API, chat page and approval page
    worker.py      the background process
"""
