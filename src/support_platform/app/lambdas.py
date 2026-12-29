"""The API on AWS Lambda. Same code as on the laptop.

    api      API Gateway        the HTTP API

Everything slow is built once per machine and kept for the next message.
"""
from __future__ import annotations

import logging
from functools import cache

logging.getLogger().setLevel(logging.INFO)
for noisy in ("httpx", "mcp", "botocore"):
    logging.getLogger(noisy).setLevel(logging.WARNING)


@cache
def worker():
    from .platform import build
    from .worker import Worker
    return Worker(build())


# ---------------------------------------------------------------- the API
@cache
def _api():
    from mangum import Mangum

    from .api import create_app, prepare
    app = create_app()
    prepare(app, worker().p)
    return Mangum(app, lifespan="off")


def api(event, context):
    return _api()(event, context)

