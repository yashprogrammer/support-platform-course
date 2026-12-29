"""Tool descriptions are instructions the model trusts, so they are pinned.

`tool_pins.json` holds a fingerprint of each approved tool: its name, its
description and its inputs. A tool that no longer matches is not given to any
agent. Tools that other companies own (the courier, the email provider) are
pinned the same way. After a reviewed change, approve it with:

    uv run python -m support_platform.integrations.pins
"""
from __future__ import annotations

import json
import logging
import pathlib

from ..core import keys

FILE = pathlib.Path(__file__).with_name("tool_pins.json")
log = logging.getLogger(__name__)


def fingerprint(t) -> str:
    return keys.digest(t.name, t.description, t.tool_call_schema.model_json_schema())


def approved(tools: dict, pins: dict | None = None) -> dict:
    pins = json.loads(FILE.read_text()) if pins is None else pins
    ok = {}
    for name, t in tools.items():
        if pins.get(name) == fingerprint(t):
            ok[name] = t
        else:
            log.error("tool %s changed since it was approved, so it is switched off", name)
    return ok


if __name__ == "__main__":
    from ..agents.agents import shop_tools
    from ..core.config import Settings
    from .courier import Courier
    from .mail import Mailer
    cfg = Settings.from_env()
    before = json.loads(FILE.read_text())
    pins = {name: fingerprint(t) for name, t in sorted(shop_tools(None).items())}
    pins[Courier.pin] = Courier(cfg.courier_mcp_url, cfg.courier_mcp_key).current_fingerprint()
    mailer = Mailer(cfg.email_mcp_url, cfg.resend_api_key, "", "", "", None)
    pins[Mailer.pin] = mailer.current_fingerprint() if cfg.resend_api_key else before.get(Mailer.pin)
    FILE.write_text(json.dumps(pins, indent=1) + "\n")
    print(f"Approved {len(pins)} tools")
