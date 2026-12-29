# 17 · Data and queues on AWS

The app stays on your laptop. Its data and queues move to AWS. That works because of one decision in branch 06: the app talks to `core/ports.py`, never to SQLite directly.

## What moves

| On the laptop | On AWS | Why this one |
|---|---|---|
| SQLite, shop data | DynamoDB | Pay per request, nothing to run |
| SQLite, saved agent steps | DynamoDB, large ones in S3 | A row can hold only 400 KB |
| Queue tables | SQS, with a queue for parked messages | Hiding, retries and parking are built in |
| Vectors in the database | S3 Vectors | Cents per month, no server |
| Uploaded files | A private S3 bucket | The browser uploads directly |

**The budget alarm comes with the first deployment**, not at the end.

```mermaid
flowchart LR
    subgraph Laptop
      API["API"]
      W["Worker + agents"]
    end
    subgraph AWS
      D[("DynamoDB")]
      Q[["SQS"]]
      S[("S3, S3 Vectors")]
    end
    API --> D & Q
    Q --> W --> D & S
```

## Do it

Open [the interactive guide](https://yashprogrammer.github.io/support-platform-course/aws-guide.html) in your browser. It has every step with the command, what you should see, and what to do if you see something else.

The short version:

```bash
export AWS_PROFILE=support-platform                      # never "default" by accident
uv sync --extra aws --extra local-search --group infra
uv run python scripts/aws.py deploy                      # about 5 minutes
uv run --env-file .env.aws python -m support_platform.app.api
uv run --env-file .env.aws python scripts/aws_check.py
```

We measured three chats from a laptop near the Region: 7, 18 and 20 seconds. Most of that is the AI thinking. One read from DynamoDB takes about 35 milliseconds.

## Where to look

| File | Job |
|---|---|
| `infra/app.py` | Everything on AWS, as code. **Read this one from top to bottom** |
| `adapters/aws.py` | The same ports as SQLite, for DynamoDB, SQS and S3 |
| `tests/test_adapters.py` | The same tests run against both |

## Tests

```bash
uv run pytest -q -n 4
```

They use a simulated AWS (moto), so they are free and need no account.

## Clean up

```bash
uv run python scripts/aws.py down
```

## Still open

The page works only on your laptop, and only while it is on.
