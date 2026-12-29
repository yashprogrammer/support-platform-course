"""Every tool, called the way an agent calls it."""
from types import SimpleNamespace

import pytest

from support_platform.agents.agents import shop_tools


class Gate:
    def call(self, token, tool, args, confirm):
        self.got = (token, tool, args)
        return "ok"


@pytest.mark.parametrize("name", sorted(shop_tools(Gate())))
def test_every_tool_passes_its_values_to_the_gate(name):
    gate = Gate()
    t = shop_tools(gate)[name]
    fields = t.tool_call_schema.model_json_schema()["properties"]
    args = {f: ["1", "2"] if spec["type"] == "array" else f"some {f}" for f, spec in fields.items()}
    runtime = SimpleNamespace(context=SimpleNamespace(handoff="token"))
    assert t.func(**args, runtime=runtime) == "ok"
    assert gate.got == ("token", name, args)


def test_product_search_finds_the_product(shop):
    token, _ = shop.acting("order_agent")
    tools = shop_tools(shop.p.gate)
    runtime = SimpleNamespace(context=SimpleNamespace(handoff=token))
    assert "Desk Lamp" in tools["find_products"].func(name="desk lamp", runtime=runtime)
