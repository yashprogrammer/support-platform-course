"""Every setting, read from the environment (and `.env`)."""
from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass, fields

from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")
SHOP = ROOT / "data" / "shops" / "everyday-store"         # one shop for now

@dataclass(frozen=True)
class Settings:
    """Field `model_fallback` is read from MODEL_FALLBACK, and so on.
    The defaults run fully offline: no keys, no cloud."""

    # models: fake | provider:model
    model: str = "fake"
    model_effort: str = ""                # reasoning effort, for models that have it
    model_timeout: float = 45.0
    # search: hash | fastembed (local AI models, about 150 MB)
    search_models: str = "hash"
    search_cache_dir: str = str(ROOT / "data" / ".models")
    # parcel tracking from another company, over MCP ("" = the pretend one in servers/)
    courier_mcp_url: str = ""
    courier_mcp_key: str = ""
    trace: str = ""                       # langfuse | "" (off)

    @classmethod
    def from_env(cls, **override) -> Settings:
        values = {}
        for f in fields(cls):
            raw = os.getenv(f.name.upper())
            if raw not in (None, ""):
                values[f.name] = type(f.default)(raw)
        return cls(**{**values, **override})
