# 08 · Human approval

Two people have to be asked: the customer before every change, and the shop's staff before a large refund.

## Learn it first

Open `learn/08_pause_and_ask.ipynb`. The agent refunds $450 to somebody who was only thinking about it. Then it stops in the middle and waits for a person's click.

## What we build

```mermaid
flowchart LR
    A["Agent wants a change"] --> P["Code works it out"] --> Y["The app shows the exact change"]
    Y -->|"customer clicks Yes"| C{"Within the limit?"}
    C -->|yes| S[("Save")]
    C -->|no| W["Support team page"] -->|"a person approves"| S
```

The question is made from facts, not from the agent's words. The yes is a click, not a sentence that the agent has to interpret.

| File | Job |
|---|---|
| `agents/toolgate.py` | Stops the agent at the moment of a change. **Read this one** |
| `shop/approvals.py` | A request can wait for days. Nobody can approve their own, and late ones move up |
| `shop/helpdesk.py` | A person takes over a chat and gives it back |
| `policies/*.cedar` | "Refused" became "needs a person" for the refund limit |

## Try it

```bash
uv sync
uv run python -m support_platform.app.api      # http://localhost:8100
```

| Do this | What happens |
|---|---|
| Return the $46.00 order | You see the exact change. Click Yes |
| Return the $241.06 order and click Yes | "A person has to approve this." Open the Support team page and approve it |
| Go back to the chat | The refund is done |
| Return the $4,293.43 order | Still refused. The 30 days are a rule that nobody can approve away |
| Write "I want to talk to a human" | The chat appears on the Support team page |

Compare the approval page with what the agent said. The approver sees only facts from the shop's records.

## Tests

```bash
uv run pytest -q -n 4
```

## On AWS, this becomes…

…the same: a waiting request is a row in the database, so no server has to stay on for it (17).

## Still open

| Problem | Solved in |
|---|---|
| Text hidden in a parcel note still reaches the agent | 09 Decision checks |
| An invented answer still reaches the customer | 09 Decision checks |
