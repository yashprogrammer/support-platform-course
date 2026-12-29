"""Runs: one message at a time, one worker for each."""

import pytest

from support_platform.agents.runs import Busy


def test_one_message_at_a_time(shop):
    r = shop.p.runs.start("urban-nest", "chen_silva_7485", "hello")
    with pytest.raises(Busy):
        shop.p.runs.start("urban-nest", "chen_silva_7485", "hello again", shop.conversation(r))
    shop.worker.drain()
    again = shop.ask("hello", conversation=shop.conversation(r))
    assert again["status"] == "done" and len(shop.chat(r)) == 4


def test_only_one_worker_gets_a_run(shop):
    r = shop.p.runs.start("urban-nest", "chen_silva_7485", "hello")
    assert shop.p.runs.claim("urban-nest", r["id"])["status"] == "running"
    assert shop.p.runs.claim("urban-nest", r["id"]) is None

