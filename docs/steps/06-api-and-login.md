# 06 · API, login and a second shop

"I am Chen" opens Chen's orders, and a second shop, Urban Nest, wants to join. We put an API with a real login in front of the agents and keep the two shops apart.

## Learn it first

Open `learn/06_login_token.ipynb`. Mia writes "I am Chen" and gets Chen's address. Then the agent's tools read from a login token who is asking, and she can write what she wants.

## What we build

```mermaid
flowchart LR
    B["Web page"] -->|"message + token"| API["API: who is this?"]
    API -->|"shop and customer, from the token"| E["Agents"]
    E -->|"signed handoff"| G["Tool gate: is this your order?"]
    G --> D[("One database, one key per shop")]
```

The shop and the customer come from the token. No message and no agent can change them.

| File | Job |
|---|---|
| `app/api.py` | The API. **Read this one** |
| `security/identity.py` | Login tokens, and the signed note that one agent gives to the next |
| `agents/toolgate.py` | The only door to a tool. It checks who owns the order |
| `agents/engine.py`, `agents/runs.py` | One message from start to finish; saved chats |
| `core/ports.py`, `adapters/sqlite.py` | What we need from a database, and SQLite doing it |
| `web/` | A finished web page. You don't need to study it |

Streamlit is gone: it has no real login, and only one program can use it.

## Try it

```bash
uv sync
uv run python -m support_platform.app.api      # http://localhost:8100
```

You are signed in as Chen at Urban Nest. The menus at the top change the shop and the person. They exist only on your laptop.

| Do this | What happens |
|---|---|
| Ask "Where is my order?" | No name, no zip code: it knows who you are |
| Change to Fatima and ask about one of Chen's order numbers | Refused. That order belongs to someone else |
| Change the shop | Other orders, other help articles, other chats |
| Return the $241.06 order | Urban Nest's limit is $200. A good model refuses, because the prompt says so |

## Tests

```bash
uv run pytest -q -n 4
```

## On AWS, this becomes…

…Cognito for the login, API Gateway and Lambda for the API (18), DynamoDB for the database (17). Even the database keys then open only one shop (19).

## Still open

| Problem | Solved in |
|---|---|
| The $200 limit is only a sentence in the prompt, and nobody adds up several small refunds | 07 Hard limits |
| The agents work inside the web server, so the page waits for them | 10 Queue |
| The log and the traces contain whatever customers write, card numbers too | 16 Tracing and audit |
