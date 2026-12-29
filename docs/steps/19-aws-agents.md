# 19 · Agents on AWS

The last piece leaves the laptop: the worker and its agents.

## What moves

| On the laptop | On AWS |
|---|---|
| `app/worker.py`, runs | A Lambda function, started by the queue. At most 4 chats at once |
| `app/worker.py`, payments, events, documents | One function each |
| The outbox relay | DynamoDB Streams: a new row starts a function |
| The clean-up every few seconds | A schedule, once a minute |
| The pretend courier | Its own function with its own key |
| The audit log | An S3 bucket with a lock |

```mermaid
flowchart LR
    Q[["runs queue"]] --> R["Lambda: agents"] -->|"key for one shop"| D[("DynamoDB")]
    D -->|"new row"| S["Lambda: stream"] --> PQ[["payments queue"]] --> P["Lambda: payments"]
    S --> A[("S3: audit log, locked")]
    M["Every minute"] --> X["Lambda: recovery"] --> D
```

### A key that opens one shop

The function with the agents asks AWS for a key that is stamped with the shop's name. The database compares the stamp with every row. Even if all our code were wrong, Urban Nest's agent can't read a row of Everyday Store.

## Do it

Open [the interactive guide](https://yashprogrammer.github.io/support-platform-course/aws-guide.html) in your browser. It has every step with the command, what you should see, and what to do if you see something else.

```bash
export AWS_PROFILE=support-platform
uv sync --extra aws --extra local-search --group infra
uv run python scripts/aws.py deploy
uv run python scripts/aws.py reset && uv run python scripts/aws_check.py
```

Then close the laptop and use your phone.

## Where to look

| File | Job |
|---|---|
| `app/lambdas.py` | One small function per job. **Read this one** |
| `infra/app.py`, "who may do what" | The permissions, and the key for one shop |

## Clean up

```bash
uv run python scripts/aws.py down
```

The audit bucket stays: it is locked for one day. Delete it in the S3 console tomorrow.

## Still open

We deploy by hand, nobody is told when something breaks, and we don't know how many customers it can take.
