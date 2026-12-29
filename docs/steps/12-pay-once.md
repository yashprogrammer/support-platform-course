# 12 · Paying exactly once

After a crash we try again, and that pays a refund twice. We can't prevent crashes. We can make a second try harmless.

## Learn it first

Open `learn/12_pay_once.ipynb`. The agent pays a refund and dies before it can write that down. The customer gets $180 for a $90 kettle. Then a fixed payment number and an outbox repair it.

## What we build

```mermaid
flowchart LR
    G["Tool gate"] -->|"saved together"| D[("Order + refund + 'pay this' + result")]
    D --> R["Relay"] --> Q[["payments queue"]] --> P["Payment worker"]
    P -->|"always the same number: rf_…-0"| B["Bank: 'already paid'"]
```

1. **One fixed number per refund.** The bank sees it twice and pays once.
2. **Everything is saved together, or nothing.** The note "pay this" lies next to the refund, in an outbox. A relay sends it on.
3. **A step that already ran returns its first result.**

| File | Job |
|---|---|
| `agents/toolgate.py`, `_refund_ops` | What is saved together. **Read this one** |
| `shop/payments.py` | The relay and the payment worker |
| `integrations/mail.py` | Customer emails use the same outbox. Without a key they are only written to the log |

## Try it

The same crash as in branch 11:

```bash
uv sync
rm -f /tmp/crash-after_provider_paid
CRASH_AT=after_provider_paid uv run python -m support_platform.app.api
```

Return the tea kettle again, click Yes, and start again without `CRASH_AT`. The terminal now says:

```
BANK: paid $94.01, payment number rf_…-0
BANK: payment number rf_…-0 is already paid, nothing to do
```

The bank was asked twice and paid once. Try the other two moments as well: `before_refund_saved` and `after_refund_saved`.

## Tests

```bash
uv run pytest -q -n 4
uv run pytest -q tests/test_chaos.py       # kills real programs at each of these moments
```

## On AWS, this becomes…

…one DynamoDB transaction. A DynamoDB stream is then the relay (19).

## Still open

| Problem | Solved in |
|---|---|
| When the AI provider is down, we are down | 13 Model gateway |
