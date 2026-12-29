"""The admin page: logins and off switches, only for the admin's own shop."""
from test_api import CHEN, head, send

from support_platform.security.people import DemoDirectory, People

URBAN, EVERYDAY = "urban-nest", "everyday-store"


def who(api, name, tenant=URBAN, ada=None):
    found = api.get("/v1/people", headers=ada or head(api, "ada", tenant, "admin")).json()
    return next((p for p in found if p["user_id"] == name), None)


def test_only_an_admin_gets_in(api):
    for other in (head(api), head(api, "amy", role="approver"), head(api, "sam", role="senior_approver")):
        assert api.get("/v1/people", headers=other).status_code == 403
        assert api.get("/v1/agents", headers=other).status_code == 403
        assert api.post("/v1/people", json={"name": "eve", "role": "admin"}, headers=other).status_code == 403
        assert api.post("/v1/people/sam", json={"active": False}, headers=other).status_code == 403


def test_a_block_works_at_once_and_only_in_this_shop(api):
    ada, amy = head(api, "ada", role="admin"), head(api, "amy", role="approver")
    assert api.get("/v1/tickets", headers=amy).status_code == 200
    assert api.post("/v1/people/amy", json={"active": False}, headers=ada).status_code == 200
    assert api.get("/v1/tickets", headers=amy).status_code == 403                          # the same, still valid token
    assert api.get("/v1/tickets", headers=head(api, "amy", EVERYDAY, "approver")).status_code == 200
    assert who(api, "amy")["active"] is False and who(api, "amy", EVERYDAY)["active"] is True
    api.post("/v1/people/amy", json={"active": True}, headers=ada)
    assert api.get("/v1/tickets", headers=amy).status_code == 200


def test_a_blocked_customer_cannot_chat(api):
    api.post(f"/v1/people/{CHEN}", json={"active": False}, headers=head(api, "ada", role="admin"))
    assert send(api, "How long does delivery take?").status_code == 403


def test_a_new_role_counts_at_once(api):
    ada, amy = head(api, "ada", role="admin"), head(api, "amy", role="approver")
    assert api.post("/v1/people/amy", json={"role": "admin"}, headers=ada).status_code == 200
    assert api.get("/v1/tickets", headers=amy).status_code == 403 and api.get("/v1/agents", headers=amy).status_code == 200


def test_the_admin_cannot_do_silly_things(api):
    ada = head(api, "ada", role="admin")
    for path, body in (("/v1/people/ada", {"active": False}), ("/v1/people/ada", {"role": "approver"}),
                       (f"/v1/people/{CHEN}", {"role": "admin"}), ("/v1/people/amy", {"role": "king"}),
                       ("/v1/people/nobody", {"active": False}), ("/v1/people", {"name": "amy", "role": "approver"}),
                       ("/v1/people", {"name": "x.everyday-store", "role": "admin"}), ("/v1/people", {"name": "bob", "role": "customer"})):
        assert api.post(path, json=body, headers=ada).status_code == 409, (path, body)


def test_a_new_login(shop):
    class Passwords(DemoDirectory):
        def add(self, tenant, login, user_id, role, password):
            self.got = (tenant, login, user_id, role, password)
            return True
    people = People(shop.table, shop.p.audit, Passwords())
    new = people.add(shop.staff("ada", "admin"), " Bob ", "approver")
    assert people.directory.got == (URBAN, "bob.urban-nest", "bob", "approver", new["password"]) and len(new["password"]) >= 14
    saved = [r for r in shop.table.query(f"T#{URBAN}", "PERSON#")]
    assert "bob" in str(saved) and new["password"] not in str(saved)                       # we never keep it


def test_the_agents_and_their_switch(api):
    ada = head(api, "ada", role="admin")
    api.post("/v1/agents/refund_agent", json={"enabled": False}, headers=ada)
    state = {a["agent"]: a["enabled"] for a in api.get("/v1/agents", headers=ada).json()}
    assert state == {"supervisor": True, "order_agent": True, "refund_agent": False, "knowledge_agent": True}
    assert all(a["enabled"] for a in api.get("/v1/agents", headers=head(api, "ada", EVERYDAY, "admin")).json())
