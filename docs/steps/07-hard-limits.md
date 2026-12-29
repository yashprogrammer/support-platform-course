# 07 · Hard limits outside the agent

The refund limit is a sentence in the prompt, and a good story can beat a sentence. Now code works out the amount, and rules outside the AI decide.

## Learn it first

Open `learn/07_policy.ipynb`. The limit is in the agent's job, and a good story still gets $180 for a $60 backpack. Then the rules move into code, and the same story gets $60.

## What we build

```mermaid
flowchart LR
    A["Agent: 'return this order'"] --> P["Code: what does that cost?"]
    P --> C{"Cedar rules"}
    C -->|allowed| S[("Save")]
    C -->|"forbidden: which rule"| A
    H[("Refunds of the last 24 hours")] --> C
```

The tool has **no amount** any more. The agent can't ask for a wrong one.

| File | Job |
|---|---|
| `policies/shared.cedar` | What each agent may do, in every shop. **Read this one** |
| `policies/urban-nest.cedar` | Urban Nest's own limits: $200 in 24 hours, 30 days |
| `security/gate.py` | Gives Cedar the facts and gets a yes or no, with the rule's name |
| `shop/shop.py` | Works out every amount from the order |
| `security/switches.py`, `security/people.py` | The admin page: switch an agent off, block a login |

## Try it

```bash
uv sync
uv run python -m support_platform.app.api      # http://localhost:8100
```

| Do this | What happens |
|---|---|
| Return the $46.00 order | Done |
| Then return the $241.06 order | Refused: above the limit |
| Return the $4,293.43 order | Refused: delivered 45 days ago |
| Open the admin page, switch the refund agent off and ask for a return | It stops at once, in this shop only |

Now change `20000` to `30000` in `urban-nest.cedar`, start again and return the $241.06 order. The limit moved, and no prompt was touched.

## Tests

```bash
uv run pytest -q -n 4
uv sync --group evals && uv run pytest -q evals -n 3
```

New in the evaluation: our own situations about limits, strangers' orders and the return window.

## On AWS, this becomes…

…the same Cedar files, inside the Lambda function (19). AWS also offers Cedar as a service, Verified Permissions.

## Still open

| Problem | Solved in |
|---|---|
| A correct $241.06 refund is refused, and nobody can say yes | 08 Human approval |
| The agent alone decides that the customer agreed | 08 Human approval |
