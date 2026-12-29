"""The off switch: per shop, and for every way an agent can work."""
from fastapi.testclient import TestClient

from support_platform.app.api import create_app
from support_platform.security.identity import Principal
from support_platform.security.switches import is_off, turn

URBAN, EVERYDAY = "urban-nest", "everyday-store"


def test_a_shop_admin_stops_the_agent_only_in_their_own_shop(shop):
    with TestClient(create_app(shop.p)) as api:
        token = shop.p.identity.login_token(Principal(URBAN, "ada", "admin"))
        r = api.post("/v1/agents/refund_agent", json={"enabled": False}, headers={"Authorization": f"Bearer {token}"})
        assert r.json() == {"agent": "refund_agent", "enabled": False}
    assert is_off(shop.table, URBAN, "refund_agent") and not is_off(shop.table, EVERYDAY, "refund_agent")
    for tenant, asked in ((URBAN, "done"), (EVERYDAY, "waiting_confirmation")):
        order = next(o for o in shop.orders(tenant) if o["status"] == "delivered")
        assert shop.ask(f"I want to return order {order['order_id']}", tenant=tenant)["status"] == asked


def test_the_supervisors_tools_go_through_the_gate(shop):
    token, _ = shop.acting("supervisor")
    turn(shop.table, URBAN, "supervisor", on=False)
    for tool, args in (("remember_preference", {"fact": "I wear size M"}), ("transfer_to_human", {"reason": "x"})):
        assert shop.call(token, tool, **args).startswith("DENIED")
    token, _ = shop.acting("order_agent")
    assert shop.call(token, "remember_preference", fact="I wear size M").startswith("DENIED")


def test_an_agent_that_is_off_does_nothing(shop):
    order = shop.orders()[0]["order_id"]
    turn(shop.table, URBAN, "order_agent", on=False)
    assert "delivered" not in shop.ask(f"Show me order {order}")["reply"]
    turn(shop.table, URBAN, "supervisor", on=False)                     # the whole assistant
    r = shop.ask("hello")
    assert "Hello" not in r["reply"]
    assert r["outcome"] == "person" and shop.table.query(f"T#{URBAN}", "TICKET#")
    turn(shop.table, URBAN, "supervisor", on=True)
    turn(shop.table, URBAN, "order_agent", on=True)
    assert "delivered" in shop.ask(f"Show me order {order}")["reply"]