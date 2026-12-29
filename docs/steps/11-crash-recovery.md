# 11 · Crash recovery

Servers die: a power cut, an update, too little memory. In branch 10 the job died with them. Now another worker finishes it.

## Learn it first

Open `learn/11_lease.ipynb`. The computer is switched off while the agent is working. Another worker goes on after the last saved step, and the first one is refused when it wakes up.

## What we build

```mermaid
sequenceDiagram
    participant Q as Queue
    participant A as Worker 1
    participant B as Worker 2
    Q->>A: job (it stays in the queue, hidden)
    A->>A: saves step 1
    Note over A: dies
    Q->>B: lease is over: the same job
    B->>B: goes on after step 1
    A--xB: wakes up: "my turn number is old", refused
```

| File | Job |
|---|---|
| `agents/runs.py` | The lease and the turn number. **Read this one** |
| `app/worker.py` | Removes a job only when it is done. After five tries it is parked |
| `core/faults.py` | Kills the program on purpose, once |
| `tests/test_chaos.py` | Real programs, really killed |

## Try it

```bash
uv sync
rm -f /tmp/crash-after_first_tool
CRASH_AT=after_first_tool uv run python -m support_platform.app.api
```

Ask "Where is order …?" with one of your numbers. The program dies in the middle. Start it again without `CRASH_AT` and wait half a minute: the chat gets its answer.

### And now the bad news

```bash
rm -f /tmp/crash-after_provider_paid
CRASH_AT=after_provider_paid uv run python -m support_platform.app.api
```

Write "I want to return the tea kettle from order …" with the number of your $241.06 order, and click Yes. The bank pays, and the program dies before it can write that down. Start again without `CRASH_AT` and watch the terminal for half a minute:

```
BANK: paid $94.01, payment number pay_1f…
BANK: paid $94.01, payment number pay_9c…
```

The new worker found an unpaid refund and **paid it a second time**. Recovery made this mistake possible.

## Tests

```bash
uv run pytest -q -n 4
```

## On AWS, this becomes…

…SQS hides a message while somebody works on it, and has a queue for parked ones (17). The lease and the saved steps move to DynamoDB.

## Still open

| Problem | Solved in |
|---|---|
| A retry pays twice | 12 Pay once |
| A crash between the refund and its payment job loses the payment | 12 Pay once |
