# 01 · Support chatbot

Customers of an online shop ask the same questions all day: how do I return something, what does delivery cost? We let an AI model answer them.

## Learn it first

Open `learn/01_agent_and_memory.ipynb`. From one model call to a first agent. The agent forgets your name, and then you give it a memory.

The lessons are notebooks: open them in VS Code or read them on GitHub. The output of a real run is saved in each one, so you can follow without a key. To run them yourself, put `GROQ_API_KEY` in `.env` (free at console.groq.com).

Each lesson stands alone and uses nothing from the project. The 📍 marks show where the project does the same thing.

## What we build

```mermaid
flowchart LR
    C["Customer"] --> P["Chat page"] --> S["Instructions + 60 help articles + whole conversation + new question"]
    S --> M["AI model"] --> P
```

| File | Job |
|---|---|
| `app.py` | The chat page, made with Streamlit |
| `src/support_platform/agents/chat.py` | Builds what the model gets to see. **Read this one** |
| `src/support_platform/ai/models.py` | Turns a name such as `openai:gpt-6.2-sol` into a model |
| `src/support_platform/core/tracing.py` | Sends every step to Langfuse, if you switch it on |
| `src/support_platform/ai/fake.py` | A stand-in without a key. It only finds the section with the most matching words |
| `data/shops/everyday-store/docs/` | The 60 help articles |

## Try it

```bash
uv sync
uv run streamlit run app.py
```

This runs offline and free. For a real model, copy `.env.example` to `.env`, set `MODEL` and its key, and start again.

| Ask | What happens |
|---|---|
| How do I return something? | A good answer from the return article |
| What does express delivery cost? | The price from the delivery article |
| Where is my order? | It can't know. A real model asks for your order number, and then can't look it up either |

Look at the token count below each answer.

### See what the AI really got

The page shows only the answer. A **trace** shows everything behind it: what the model read, what it wrote, how long it took and what it cost. Make a free account at cloud.langfuse.com, create a key there, and put this in `.env`:

```bash
TRACE=langfuse
LANGFUSE_PUBLIC_KEY=pk-lf-…
LANGFUSE_SECRET_KEY=sk-lf-…
```

Use the web address that Langfuse shows next to your keys as `LANGFUSE_BASE_URL`. Start the app again, ask something, and open the newest `support chat` in Langfuse. You see all 60 help articles in one message. Each chat is one session.

Keep it on for the whole course. In 02 you see each tool, and in 05 which agent called which.

## Tests

```bash
uv run pytest -q
```

## On AWS, this becomes…

…the same model call, made from a Lambda function (branch 19). The chat history moves to DynamoDB (17).

## Still open

Tests in `tests/test_still_open.py` pass **while a problem is there**. The branch that solves it removes the test.

| Problem | Solved in |
|---|---|
| It can talk, but it can't see or do anything | 02 Tools |
| Every message pays for all 60 articles, about 4,000 tokens for a simple "hi" | 04 Help search |
| The staff-only fraud guide is in the prompt too. Our test model refused to share it, but a refusal is not a lock | 04 Help search |
| The app calls one AI company directly. When it is down, so are we | 13 Model gateway |
| A trace contains everything the customer writes, a card number too. Use invented customers only | 16 Tracing and audit |
