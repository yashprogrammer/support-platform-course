"""Every setting, read from the environment (and `.env`)."""
from __future__ import annotations

import os
import pathlib
from dataclasses import dataclass, fields
from functools import cache

from dotenv import load_dotenv

ROOT = pathlib.Path(__file__).resolve().parents[3]
load_dotenv(ROOT / ".env")
DEV_SECRET = "local-development-only-not-a-secret"


@cache
def _load_secrets(path: str) -> None:
    """/support-platform/OPENAI_API_KEY becomes the variable OPENAI_API_KEY."""
    import boto3
    pages = boto3.client("ssm").get_paginator("get_parameters_by_path").paginate(Path=path, WithDecryption=True)
    for p in (p for page in pages for p in page["Parameters"]):
        os.environ.setdefault(p["Name"].rsplit("/", 1)[1], p["Value"])


@dataclass(frozen=True)
class Settings:
    """Field `model_fallback` is read from MODEL_FALLBACK, and so on.
    The defaults run fully offline: no keys, no cloud."""

    app_env: str = "dev"                  # dev | prod
    # storage
    store: str = "sqlite"                 # sqlite | aws
    sqlite_path: str = str(ROOT / "data" / "support.sqlite")
    table_name: str = "support-platform"
    steps_table_name: str = "support-platform-steps"
    aws_region: str = "us-east-1"
    visibility_seconds: float = 30.0       # an unfinished message comes back after this
    steps_bucket: str = ""                # AWS: saved steps over 350 KB
    vectors_bucket: str = ""              # AWS: help articles in S3 Vectors ("" = in the table)
    tenant_role_arn: str = ""             # AWS: a role that can only open one shop
    secrets_path: str = ""                # AWS: read API keys from Parameter Store
    # identity
    jwt_secret: str = DEV_SECRET
    cognito_pool: str = ""                # AWS: customers sign in with Cognito
    cognito_client: str = ""
    cognito_domain: str = ""
    # models: fake | provider:model | gateway:model
    model: str = "fake"                   # used wherever the next two are empty
    model_supervisor: str = ""
    model_specialist: str = ""
    model_fallback: str = ""              # comma-separated, tried in order
    model_ab: str = ""                    # the challenger in an A/B test …
    model_ab_percent: int = 0             # … and its share of conversations
    model_gateway_url: str = ""           # AgentCore Gateway or Bifrost
    model_gateway_key: str = ""
    model_effort: str = ""                # reasoning effort, for models that have it
    backup_effort: str = ""               # the same for the backups ("" = like the main model)
    model_timeout: float = 45.0
    daily_token_budget: int = 2_000_000   # per shop
    # decision checks: rules | openai-decisions:<model> | provider:model
    decision_model: str = ""              # "" = rules with MODEL=fake, else MODEL
    decision_backup: str = ""
    decision_second: str = ""             # a stronger model, asked only when a check says stop
    # search: hash | fastembed (local AI models, about 150 MB)
    search_models: str = "hash"
    search_cache_dir: str = str(ROOT / "data" / ".models")
    # parcel tracking from another company, over MCP ("" = the pretend one in servers/)
    courier_mcp_url: str = ""
    courier_mcp_key: str = ""
    # email over MCP, sent by Resend. Off without a key or without an address
    resend_api_key: str = ""
    email_mcp_url: str = "https://mcp.resend.com/mcp"
    email_from: str = "onboarding@resend.dev"      # Resend's own; yours needs a domain you own
    email_to: str = ""                    # every email goes here: the demo customers are not real
    site_url: str = "http://localhost:8100"
    # uploaded documents, read by LlamaParse. Without a key only .md and .txt work
    llama_cloud_api_key: str = ""
    llama_cloud_url: str = "https://api.cloud.llamaindex.ai"      # Europe: https://api.cloud.eu.llamaindex.ai
    files_bucket: str = ""                # AWS: the files in S3 ("" = in a folder next to the database)
    # requests
    lease_seconds: float = 30.0
    max_attempts: int = 3
    requests_per_min: int = 120          # per signed-in user
    trace: str = ""                       # langfuse | "" (off)
    crash_at: str = ""                    # demos and tests: die at this point, once

    @classmethod
    def from_env(cls, **override) -> Settings:
        if path := os.getenv("SECRETS_PATH"):
            _load_secrets(path)
        values = {}
        for f in fields(cls):
            raw = os.getenv(f.name.upper())
            if raw not in (None, ""):
                values[f.name] = type(f.default)(raw)
        return cls(**{**values, **override})

    def problems(self) -> list[str]:
        """Fine on a laptop, unsafe in production. Checked at startup."""
        if self.app_env != "prod":
            return []
        issues = []
        if self.jwt_secret == DEV_SECRET:
            issues.append("JWT_SECRET is the development one")
        if self.model == "fake":
            issues.append("MODEL is fake")
        if self.store == "sqlite":
            issues.append("STORE is sqlite (one machine only)")
        if not self.courier_mcp_url.startswith("https://"):
            issues.append("COURIER_MCP_URL is not an https address")
        if self.crash_at:
            issues.append("CRASH_AT is set")
        return issues
