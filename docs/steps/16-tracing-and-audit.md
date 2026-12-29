# 16 · Tracing and audit

A customer asks why a refund was refused last week. We need two different things: a **trace** to find out how the agents worked, and an **audit log** to prove what happened. We have had traces since 01, but with the customers' private data in them. Now that data stays out, and the audit log is new.

## Learn it first

Two notebooks:

- `learn/16_audit_chain.ipynb`: every action of the agent goes into a diary, and somebody tries to change it.
- `learn/16_private_data.ipynb`: a trace shows each step of the agent, and that a card number went to the AI company. Labels repair that.

## What we build

```mermaid
flowchart LR
    M["Message with private data"] --> V["Labels: [EMAIL_1], [CARD_1]"] --> A["AI model"]
    A --> T["Trace in Langfuse: labels only"]
    A --> G["Tool gate"] --> U[("Audit log: each line sealed with the one before")]
    A --> B["Labels back to real data"] --> C["Customer"]
```

| | Trace | Audit log |
|---|---|---|
| Answers | Why was it slow, expensive or wrong? | Who did what, and who allowed it? |
| May be lost | Yes | Never |
| Private data | None | Only what is needed |
| File | `core/tracing.py` | `core/journal.py`. **Read this one** |

`security/privacy.py` replaces private data before the AI sees it. `core/redact.py` does the same for our own log.

## Try it

```bash
uv sync
uv run python -m support_platform.app.api      # http://localhost:8100
```

| Do this | What happens |
|---|---|
| Write "Hello, my card is 4242 4242 4242 4242" | The number is not in the log |
| Return the $1,635.75 order. Approve it as Amy on the Support team page | The refund goes out, and every step is in the audit log |

Read the audit log of Chen's newest chat: which agent asked, who approved, what changed.

```bash
uv run python -m support_platform.core.journal
```

The last line says "Nobody changed this log." Now be the cheat. Write into the database that Sam approved it, not Amy:

```bash
sqlite3 data/support.sqlite "UPDATE items SET body = replace(body, '\"amy\"', '\"sam\"') WHERE pk LIKE '%#AUDIT#%'"
uv run python -m support_platform.core.journal
```

It says "SOMEBODY CHANGED THIS LOG."

Now compare the traces (`TRACE=langfuse`, see 01). Write "Hello, my card is 4242 4242 4242 4242" in branch 15 and here, and open both in Langfuse. In 15 you can read the number. Here you see `[card removed]`.

## Tests

```bash
uv run pytest -q -n 4
```

The list of open problems is empty now. `tests/test_still_open.py` is gone.

## On AWS, this becomes…

…the audit log in an S3 bucket with a lock. Nobody can delete a line, not even the owner of the account (19).

## What is next

Everything runs on one laptop. When you close it, both shops lose their support team. Module 5 moves it to AWS, one part at a time.
