"""Remove personal data before text goes to an outside model or a log.

Order numbers stay: they mean nothing outside the shop, and checks need them.
"""
from __future__ import annotations

import re

PATTERNS = [
    ("[card]", re.compile(r"\b(?:\d[ -]?){13,16}\b")),
    ("[email]", re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")),
    ("[phone]", re.compile(r"(?<![\w#])\+?\(?\d{3}\)?[ .-]?\d{3}[ .-]?\d{4}\b")),
    ("[ssn]", re.compile(r"\b\d{3}-\d{2}-\d{4}\b")),
    ("[address]", re.compile(
        r"\b\d+ [A-Z][\w ]+? (?:Street|St|Avenue|Ave|Road|Rd|Lane|Ln|Drive|Dr|Boulevard|Blvd|"
        r"Court|Ct|Way|Highway|Parkway|Circle)\b(?:,? (?:Suite|Apt|Unit) \w+)?")),
]


def redact(text: str) -> str:
    for label, pattern in PATTERNS:
        text = pattern.sub(label, text)
    return text


def hide_typed(text: str) -> str:
    """What a customer types goes to the agents, because they may need a new
    address. No task needs a full card number, an email or a phone number."""
    text = PATTERNS[0][1].sub("[card removed]", text)
    text = PATTERNS[1][1].sub("[email removed]", text)
    text = PATTERNS[3][1].sub("[number removed]", text)
    return re.sub(r"(?<![\w#])\+?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b", "[phone removed]", text)
