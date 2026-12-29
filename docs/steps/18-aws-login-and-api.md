# 18 · Login and API on AWS

The page gets a public address and a real login. The agents still run on your laptop: AWS puts the work into the queue, and your laptop takes it out.

## What moves

| On the laptop | On AWS |
|---|---|
| Our own login tokens | Cognito. It also shows the login page and stores the passwords |
| `app/api.py` with uvicorn | The same `app/api.py` in a Lambda function, behind API Gateway |
| Web pages | Served by the same function |
| Keys in `.env` | Parameter Store, encrypted |

```mermaid
flowchart LR
    P["Phone"] --> G["API Gateway"] --> F["Lambda: API"] --> D[("DynamoDB")]
    P -->|signs in| C["Cognito"]
    F --> Q[["SQS"]] --> L["Your laptop: agents"] --> D
```

API Gateway checks every token before our code even starts.

## Do it

Open [the interactive guide](https://yashprogrammer.github.io/support-platform-course/aws-guide.html) in your browser. It has every step with the command, what you should see, and what to do if you see something else.

You need Docker, because a Lambda function is a container here. The short version:

```bash
export AWS_PROFILE=support-platform
uv sync --extra aws --extra local-search --group infra
uv run python scripts/aws.py deploy
uv run --env-file .env.aws python -m support_platform.app.worker      # the agents, on your laptop
```

Open the address on your phone and sign in. The user names and the password are in `.aws-login.json`, which git ignores.

**Now stop the worker and send a message.** The page takes it, and it waits. Start the worker, and the answer comes. The queue connects two worlds that don't know each other.

## Where to look

| File | Job |
|---|---|
| `infra/app.py` | New: sign-in, functions, front door |
| `app/lambdas.py` | A few lines that turn our API into a Lambda function. **Read this one** |
| `infra/Dockerfile` | What goes into the container |

## Clean up

```bash
uv run python scripts/aws.py down
```

## Still open

Close the laptop, and nobody answers.
