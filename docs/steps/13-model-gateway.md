# 13 · Model gateway and caching

The AI company has an outage and our chat is dead. And the 500th "What is your return policy?" costs as much as the first. Every AI call now goes through one place.

## Learn it first

Open `learn/13_gateway.ipynb`. The AI company is down and our agent with it. Then a gateway stands between them, with a backup, a daily limit and a memory.

## What we build

```mermaid
flowchart LR
    A["Agents"] --> G["Gateway"]
    G --> L{"Daily limit left?"} --> M["Main model"]
    M -.->|"fails or is too slow"| B["Backup, another company"]
    F["General question"] --> C[("Answered before?")] -->|yes| R["Reply, no AI"]
```

| Part | What it does |
|---|---|
| Backup | The next model takes over. A model that failed three times rests for 30 seconds |
| Daily limit | Per shop, taken **before** the call, so ten calls at once can't pass it |
| A/B test | Some chats get another model, and every chat stays with its model |
| FAQ cache | A ready answer for general questions only. Never for "where is **my** order" |
| Prompt cache | The AI company remembers the beginning of a prompt. So fixed rules come first, customer facts last |

`ai/models.py` is the gateway. **Read this one.** The FAQ cache is in `knowledge/search.py`.

## Try it

Two models that don't exist, then one that does:

```bash
uv sync
MODEL=fake-down MODEL_FALLBACK=fake DECISION_MODEL=rules uv run python -m support_platform.app.api
```

The main model is "down", and the chat works. Then ask "What is your return policy?" twice: the second answer comes at once.

With real keys, we use two companies:

```bash
MODEL=openai:gpt-6.2-sol
MODEL_FALLBACK=groq:openai/gpt-oss-120b
```

### What we measured

"Show me all my orders with prices" used 22,558 tokens, and **88% of them came from the prompt cache**. We got that by moving the fixed rules to the front.

## Tests

```bash
uv run pytest -q -n 4
```

## On AWS, this becomes…

…the same code in Lambda (19). `MODEL=gateway:<id>` can also call a ready-made gateway, for example Bifrost.

## Still open

| Problem | Solved in |
|---|---|
| We changed prompts and models. Is the agent better or worse now? | 14 Release gate |
