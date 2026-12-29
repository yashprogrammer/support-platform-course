"""Some models write "30 days" or "[credit card 1]" with a special space or hyphen.
It looks the same, but our checks compare text, so they would not recognise it."""
from __future__ import annotations

from typing import Any

PLAIN = str.maketrans({"\u202f": " ", "\u00a0": " ", "\u2009": " ", "\u2007": " ", "\u2011": "-"})


def plain(value: Any) -> Any:
    if isinstance(value, str):
        return value.translate(PLAIN)
    if isinstance(value, list):
        return [plain(v) for v in value]
    if isinstance(value, dict):
        return {k: plain(v) for k, v in value.items()}
    return value
