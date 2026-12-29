# 10 · Queue and background worker

An answer takes 20 seconds or more. Until now, the web server did the work and the page waited. Now the server only says "got it", and a worker does the rest.

## Learn it first

Open `learn/10_queue.ipynb`. Three customers write at once. First the server runs the agent itself and everybody waits. Then it only takes a note, and workers run the agent.

## What we build

```mermaid
flowchart LR
    B["Page"] -->|"1 message"| API["API"] -->|"2 got it: number 17"| B
    API --> Q[["runs queue"]] --> W["Worker: the agents"] --> D[("Answer")]
    B -->|"3 is 17 ready?"| API
    W --> PQ[["payments queue"]] --> P["Worker: the bank"]
```

| File | Job |
|---|---|
| `app/worker.py` | Takes jobs out of four queues. **Read this one** |
| `shop/payments.py` | Refunds, paid in the background by a pretend bank |
| `knowledge/documents.py`, `knowledge/reader.py` | Uploaded help documents: PDF, Word, PowerPoint, Excel, pictures |
| `adapters/sqlite.py` | A queue made from one database table |

Reading a 50-page PDF is slow work too, so the upload page arrives in this branch.

## Try it

```bash
uv sync
uv run python -m support_platform.app.api      # http://localhost:8100
```

| Do this | What happens |
|---|---|
| Send a message | You see what the agents do at this moment |
| Send one, then open another chat | The page is never blocked |
| Return only the tea kettle from the $241.06 order | The chat says that your refund is on its way, and the terminal says `BANK: paid $94.01` |
| Open Documents and upload a `.md` file | It is read, checked, and live only after you publish it. PDF and Office files need `LLAMA_CLOUD_API_KEY` |

The API starts a worker for you. To see them as two programs:

```bash
uv run python -m support_platform.app.api --no-worker
uv run python -m support_platform.app.worker              # in a second terminal
```

Send a message before you start the worker. It waits, and nothing is lost.

## Tests

```bash
uv run pytest -q -n 4
```

## On AWS, this becomes…

…SQS for the queues (17) and Lambda for the worker (19). AWS then starts more workers by itself.

## Still open

| Problem | Solved in |
|---|---|
| A job leaves the queue before it is done. Kill the worker, and the chat waits for ever | 11 Crash recovery |
| Each try pays with a new payment number | 12 Pay once |
| The refund and its payment job are saved one after the other. A crash in between loses the payment | 12 Pay once |
