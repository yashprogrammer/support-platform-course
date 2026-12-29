"""The off switch: per shop, and for every way an agent can work."""
from fastapi.testclient import TestClient

from support_platform.app.api import create_app
from support_platform.security.identity import Principal
from support_platform.security.switches import is_off, turn

URBAN, EVERYDAY = "urban-nest", "everyday-store"


def spy_on_models(shop):
    calls, real = [], shop.p.models.call

    def call(route, *a, **k):
        calls.append(route)
        return real(route, *a, **k)
    shop.p.models.call = call
    return calls


def test_a_shop_admin_stops_the_agent_only_in_their_own_shop(shop):
    with TestClient(create_app(shop.p)) as api:
        token = shop.p.identity.login_token(Principal(URBAN, "ada", "admin"))
        r = api.post("/v1/agents/refund_agent", json={"enabled": False}, headers={"Authorization": f"Bearer {token}"})
        assert r.json() == {"agent": "refund_agent", "enabled": False}
    assert is_off(shop.table, URBAN, "refund_agent") and not is_off(shop.table, EVERYDAY, "refund_agent")
    for tenant, asked in ((URBAN, "done"), (EVERYDAY, "waiting_confirmation")):
        order = next(o for o in shop.orders(tenant) if o["status"] == "delivered")
        assert shop.ask(f"I want to return order {order['order_id']}", tenant=tenant)["status"] == asked


def test_the_supervisor_can_be_switched_off(shop):
    calls = spy_on_models(shop)
    turn(shop.table, URBAN, "supervisor", on=False)
    r = shop.ask("remember that I wear size M")
    assert (r["status"], r["outcome"]) == ("done", "person") and calls == []         # no model was called
    assert shop.table.query(f"T#{URBAN}#U#chen_silva_7485", "MEMORY#") == []
    assert shop.table.query(f"T#{URBAN}", "TICKET#")                                  # a person knows about it
    turn(shop.table, URBAN, "supervisor", on=True)
    shop.ask("remember that I wear size M", conversation=shop.conversation(r))
    assert [m["fact"] for m in shop.table.query(f"T#{URBAN}#U#chen_silva_7485", "MEMORY#")] == ["I wear size M"]


def test_the_supervisors_tools_go_through_the_gate(shop):
    token, _ = shop.acting("supervisor")
    turn(shop.table, URBAN, "supervisor", on=False)
    for tool, args in (("remember_preference", {"fact": "I wear size M"}), ("transfer_to_human", {"reason": "x"})):
        assert shop.call(token, tool, **args).startswith("DENIED")
    token, _ = shop.acting("order_agent")
    assert shop.call(token, "remember_preference", fact="I wear size M").startswith("DENIED")


def test_a_specialist_that_is_off_never_calls_a_model(shop):
    calls = spy_on_models(shop)
    turn(shop.table, URBAN, "order_agent", on=False)
    r = shop.ask(f"Show me order {shop.orders()[0]['order_id']}")
    assert r["outcome"] == "person" and "specialist" not in calls


def test_general_questions_stop_with_the_knowledge_agent(shop):
    question = "What is your return policy?"
    assert "30 days" in shop.ask(question)["reply"]                                   # now it is in the cache
    calls = spy_on_models(shop)
    turn(shop.table, URBAN, "knowledge_agent", on=False)
    r = shop.ask(question)
    assert r["outcome"] == "person" and "30 days" not in r["reply"] and calls == []   # not even from the cache
    assert shop.ask(question, tenant=EVERYDAY)["outcome"] == "resolved"               # the other shop carries on