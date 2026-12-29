"""Reads an uploaded document: its text, tables, charts and pictures.

LlamaParse (by LlamaIndex) turns PDF, Word, PowerPoint, Excel and images into
Markdown, page by page, and cuts out the pictures. Reading takes seconds to
minutes, so it is a job at their side: `start` it, then ask for the `result`.

Then `pieces` cuts the text into parts that search can handle. Every part keeps
its heading and its page, so an answer can say exactly where it comes from.
"""
from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field

import httpx

from ..core.text import plain

MAX_PAGES, MAX_PICTURES = 100, 40
OURS = ("md", "txt")                                     # plain text: no need to send it anywhere
IMAGES = ("png", "jpg", "jpeg", "webp")
FORMATS = (*OURS, "pdf", "docx", "doc", "rtf", "odt", "pptx", "ppt", "xlsx", "xls", "csv", "html", *IMAGES)
SHOWN = {"image/png": "png", "image/jpeg": "jpg", "image/webp": "webp"}      # pictures a browser can show
PLACE = dict.fromkeys(("pptx", "ppt"), "Slide") | dict.fromkeys(("xlsx", "xls", "csv"), "Sheet") | dict.fromkeys((*OURS, *IMAGES), "")


class Unreadable(Exception):
    """This file will not work, however often we try. The text is for the admin."""


@dataclass
class Picture:
    page: int
    data: bytes
    mime: str


@dataclass
class Reading:
    pages: list[tuple[int, str]]
    pictures: list[Picture] = field(default_factory=list)


class LlamaParse:
    def __init__(self, key: str, url: str):
        self.key, self.url = key, f"{url}/api/v2/parse"

    def _call(self, method: str, path: str = "", **kw) -> dict:
        r = httpx.request(method, self.url + path, headers={"Authorization": f"Bearer {self.key}"}, timeout=60, **kw)
        if r.status_code in (400, 413, 415, 422):
            raise Unreadable("LlamaParse can't open this file. Is it damaged or protected with a password?")
        r.raise_for_status()
        return r.json()

    def start(self, name: str, data: bytes) -> str:
        if not self.key:
            raise Unreadable("Only .md and .txt files can be read without a LlamaParse key (LLAMA_CLOUD_API_KEY).")
        image = name.rsplit(".", 1)[-1] in IMAGES
        settings = {"tier": "agentic", "version": "latest", "page_ranges": {"max_pages": MAX_PAGES}, "output_options": {
            "images_to_save": ["screenshot"] if image else ["embedded", "layout"],
            "markdown": {"tables": {"output_tables_as_markdown": True}}}}
        return self._call("POST", "/upload", files={"file": (name, data)}, data={"configuration": json.dumps(settings)})["id"]

    def result(self, job: str) -> Reading | None:
        """None while they are still reading."""
        state = self._call("GET", f"/{job}")["job"]
        if state["status"] in ("FAILED", "CANCELLED"):
            raise Unreadable("LlamaParse could not read this file. Is it damaged or protected with a password?")
        if state["status"] != "COMPLETED":
            return None
        got = self._call("GET", f"/{job}", params={"expand": ["markdown", "images_content_metadata"]})
        pages = [(p["page_number"], p.get("markdown") or "") for p in got["markdown"]["pages"]]
        images = (got.get("images_content_metadata") or {}).get("images", [])
        return Reading(pages, [Picture(page, httpx.get(url, timeout=60).raise_for_status().content, mime)
                               for page, url, mime in choose(images)])

    def forget(self, job: str) -> None:
        """They keep a file for 48 hours. We don't need it that long."""
        self._call("DELETE", f"/{job}")


def choose(images: list[dict]) -> list[tuple[int, str, str]]:
    """The pictures worth keeping: the originals from the file, plus drawings and
    charts that are not a picture in the file. No icons, no tables."""
    page = lambda i: int(re.search(r"p(?:age_)?(\d+)", i["filename"])[1])      # noqa: E731
    big = [i for i in images if i["content_type"] in SHOWN and (b := i.get("bbox")) and b["w"] >= 80 and b["h"] >= 50]
    kept = [i for i in big if i["category"] in ("embedded", "screenshot")]
    for i in big:
        if i["category"] == "layout" and i.get("label") in ("image", "chart") and not any(
                page(k) == page(i) and _overlap(k["bbox"], i["bbox"]) for k in kept):
            kept.append(i)
    return sorted((page(i), i["presigned_url"], i["content_type"]) for i in kept)


def _overlap(a: dict, b: dict) -> bool:
    w = min(a["x"] + a["w"], b["x"] + b["w"]) - max(a["x"], b["x"])
    h = min(a["y"] + a["h"], b["y"] + b["h"]) - max(a["y"], b["y"])
    return w > 0 and h > 0 and w * h > .5 * min(a["w"] * a["h"], b["w"] * b["h"])


def without_logos(pictures: list[Picture]) -> list[Picture]:
    """The same picture on three pages is decoration. On two pages, one is enough."""
    pages: dict[str, list[Picture]] = {}
    for p in pictures:
        pages.setdefault(hashlib.sha256(p.data).hexdigest(), []).append(p)
    return [same[0] for same in pages.values() if len(same) < 3]


# ---------------------------------------------------------------- cutting
def name_of(text: str) -> str:
    """A heading or file name that is safe inside a source mark like [Lamp guide: Cleaning]."""
    return re.sub(r"\s+", " ", re.sub(r"[\[\]#*`|]", "", text).replace(";", ",").replace(":", " -")).strip(" -")[:80]


def clean(text: str, pictures: bool) -> str:
    text = re.sub(r"<!--.*?-->|!\[[^\]]*\]\([^)]*\)", "", plain(text), flags=re.S)
    if pictures:                                         # a drawing as code: our own description is better
        text = re.sub(r"```mermaid.*?```", "", text, flags=re.S)
    text = re.sub(r"\[([^\]]+)\]\((\S+?)\)", r"\1 (\2)", text)
    return text.replace("[", "(").replace("]", ")")      # square brackets are our source marks


def pieces(title: str, kind: str, reading: Reading, room: int = 1400) -> list[dict]:
    """One part per heading and page. A longer one is cut between paragraphs, and
    a long table repeats its header, so that every part makes sense alone."""
    out, head = [], ""
    for number, text in reading.pages:
        word = PLACE.get(kind, "Page")
        place = f"{word} {number}" if word else ""
        body: list[str] = []

        def save(place=place) -> None:
            if words := "\n\n".join(body).strip():                             # noqa: B023 - used at once
                out.append({"title": f"{title}: {head or place or 'Text'}", "text": words, "place": place})     # noqa: B023
            body.clear()                                                       # noqa: B023

        for block in _blocks(clean(text, any(p.page == number for p in reading.pictures)), room):
            if m := re.match(r"#{1,6}\s+(.+)", block):
                save()
                head = name_of(m[1])
                continue
            if body and sum(map(len, body)) + len(block) > room:
                save()
            body.append(block)
        save()
    return out


def _blocks(text: str, room: int):
    """Headings, paragraphs and tables, none longer than `room`."""
    text = re.sub(r"^(#{1,6}\s.+)$", r"\n\1\n", text, flags=re.M)
    for block in (b.strip() for b in re.split(r"\n\s*\n", text)):
        rows = block.split("\n")
        if len(block) <= room:
            if block:
                yield block
        elif block.startswith("|") and len(rows) > 2:
            top, part = rows[:2], []
            for row in rows[2:]:
                if part and sum(map(len, top + part)) + len(row) > room:
                    yield "\n".join(top + part)
                    part = []
                part.append(row[:room])
            yield "\n".join(top + part)
        else:
            part = ""
            for bit in re.findall(rf".{{1,{room}}}(?:(?<=[.!?\n])\s*|$)|.{{1,{room}}}", block, flags=re.S):
                part = bit.strip()
                if part:
                    yield part


def numbered(parts: list[dict]) -> list[dict]:
    """Two parts under one heading become "Cleaning" and "Cleaning (2)": a source
    mark must point at exactly one of them."""
    seen: dict[str, int] = {}
    for p in parts:
        key = p["title"].lower()
        seen[key] = seen.get(key, 0) + 1
        if seen[key] > 1:
            p["title"] += f" ({seen[key]})"
    return parts
