"""The admin page: logins and off switches, only for the admin's own shop."""
from test_api import CHEN, head, send

URBAN, EVERYDAY = "urban-nest", "everyday-store"


def who(api, name, tenant=URBAN, ada=None):
    found = api.get("/v1/people", headers=ada or head(api, "ada", tenant, "admin")).json()
    return next((p for p in found if p["user_id"] == name), None)


def test_a_blocked_customer_cannot_chat(api):
    api.post(f"/v1/people/{CHEN}", json={"active": False}, headers=head(api, "ada", role="admin"))
    assert send(api, "How long does delivery take?").status_code == 403


def test_the_agents_and_their_switch(api):
    ada = head(api, "ada", role="admin")
    api.post("/v1/agents/refund_agent", json={"enabled": False}, headers=ada)
    state = {a["agent"]: a["enabled"] for a in api.get("/v1/agents", headers=ada).json()}
    assert state == {"supervisor": True, "order_agent": True, "refund_agent": False, "knowledge_agent": True}
    assert all(a["enabled"] for a in api.get("/v1/agents", headers=head(api, "ada", EVERYDAY, "admin")).json())


def test_only_an_admin_gets_in(api):
    assert api.get("/v1/people", headers=head(api)).status_code == 403
    assert api.get("/v1/agents", headers=head(api)).status_code == 403
    assert api.get("/v1/people", headers=head(api, "ada", role="admin")).status_code == 200