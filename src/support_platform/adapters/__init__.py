"""Swap the laptop for AWS with one setting: STORE=sqlite or STORE=aws."""
from __future__ import annotations

from dataclasses import dataclass

from ..core.config import Settings
from ..core.ports import Files, Queue, Table

QUEUES = ("runs", "payments", "events", "documents")


@dataclass
class Storage:
    table: Table
    queue: Queue
    checkpointer: object          # LangGraph's saved steps
    files: Files


def open_files(cfg: Settings) -> Files:
    if cfg.files_bucket:
        from .aws import S3Files
        return S3Files(cfg.files_bucket, cfg.aws_region)
    from .sqlite import LocalFiles
    return LocalFiles(cfg.sqlite_path + "-files")


def open_storage(cfg: Settings) -> Storage:
    if cfg.store == "aws":
        from .aws import open_aws
        return open_aws(cfg)
    from .sqlite import open_sqlite
    return open_sqlite(cfg)
