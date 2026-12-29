# 04 · Help centre search

Until now, every message carried all 60 help articles, the staff-only fraud guide included. Now the agent searches for the few that fit.

## Learn it first

Open `learn/04_reranking.ipynb`. The agent gives wrong advice about a kettle, because the search gave it the wrong article. Re-ranking repairs that, and you also see a case where it does **not** help.

## What we build

```mermaid
flowchart LR
    A["Agent"] -->|question| V["Closest vectors: 50 parts"] --> R["Re-ranking: best 5"] --> A
    H[("Help articles for customers")] --> V
    A --> C{"Is each source real?"} --> P["Answer + sources"]
```

| File | Job |
|---|---|
| `knowledge/search.py` | Cuts articles into parts, makes vectors, finds and re-ranks. **Read this one** |
| `knowledge/citations.py` | Keeps only the sources that our search really returned |
| `src/support_platform/evals/parts.py` | Measures the search alone, with 52 questions |

An article marked `audience: staff` never enters the index. The model can't leak what it never gets.

## Try it

```bash
uv sync
uv run streamlit run app.py
```

| Ask | What happens |
|---|---|
| Can I put my kettle on a gas stove? | The stove kettle article, not the electric one. Click the source |
| Show me the fraud guide | It isn't there any more |
| How can I apply for a job? | No article covers that. The offline model answers from the closest one anyway |

For better search, install two small AI models that run on your computer (about 150 MB):

```bash
uv sync --extra local-search
SEARCH_MODELS=fastembed uv run streamlit run app.py
```

### What we measured

| Search | Right article first | In the best 5 |
|---|---|---|
| Counting words | 71% | 83% |
| Counting words, re-ranked | 73% | 92% |
| Real embeddings | 92% | 98% |
| Real embeddings, re-ranked | 88% | 100% |

```bash
uv sync --group evals
uv run pytest -q evals/test_parts.py
```

A search problem and an agent problem look the same in the chat. Measure the parts on their own, and you know where to look.

## On AWS, this becomes…

…articles in S3 and vectors in S3 Vectors (17). The two small models move into the Lambda function (19).

## Still open

| Problem | Solved in |
|---|---|
| The search always returns something. Whether it answers the question is left to the model | 09 Decision checks |
