"""Which help articles an answer is based on.

The AI marks a fact with the title of its article: "3 to 5 days [Shipping:
Delivery time]". That alone proves nothing, because an AI can invent a title.
So only an article that our own search returned in this chat is kept, with the
shop's original text. Any other mark is removed before the customer sees it.
"""
from __future__ import annotations

import re

MARK = re.compile(r"[ \t]*\[([^\[\]\n]+:[^\[\]\n]+)\]")          # labels like [credit card 1] have no colon
ARTICLE = re.compile(r"^\[([^\[\]\n]+)\]\n(.+?)(?=\n\n\[|\n</untrusted>|\Z)", re.M | re.S)


def articles(text: str) -> list[dict]:
    """The articles in a search result, as `Hit.cite()` wrote them."""
    return [{"title": t, "text": body.strip()} for t, body in ARTICLE.findall(text)]


def check(reply: str, found: list[dict]) -> tuple[str, list[dict]]:
    """The reply with only real marks, and the articles behind them in the
    order they appear."""
    known, used = {_same(a["title"]): a for a in found}, {}

    def keep(m: re.Match) -> str:
        real = [known[k] for k in map(_same, m[1].split(";")) if k in known]
        used.update({a["title"]: a for a in real})
        return "".join(f" [{a['title']}]" for a in real)
    text = MARK.sub(keep, reply).strip()
    return text, list(used.values())


def _same(title: str) -> str:
    return re.sub(r"^article: ", "", " ".join(title.lower().split())).strip(" .\"'“”*")
