"""Runs: one message at a time."""

import pytest

from support_platform.agents.runs import Busy


def test_one_message_at_a_time(shop):
    r = shop.p.runs.start("urban-nest", "chen_silva_7485", "hello")
    with pytest.raises(Busy):
        shop.p.runs.start("urban-nest", "chen_silva_7485", "hello again", shop.conversation(r))
    shop.p.engine.work("urban-nest", r["id"])
    again = shop.ask("hello", conversation=shop.conversation(r))
    assert again["status"] == "done" and len(shop.chat(r)) == 4

