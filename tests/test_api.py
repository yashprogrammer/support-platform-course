"""The HTTP API: sign-in, ownership, confirmation, approvals."""
import jwt
import pytest
from fastapi.testclient import TestClient

from support_platform.app.api import create_app
from support_platform.core.config import Settings
from support_platform.security.identity import Principal

CHEN, FATIMA = "chen_silva_7485", "fatima_anderson_7445"


def head(api, user=CHEN, tenant="urban-nest", role="customer"):
    return {"Authorization": "Bearer " + api.shop.p.identity.login_token(Principal(tenant, user, role))}


def send(api, text, headers=None, **body):
    r = api.post("/v1/chat", json={"message": text, **body}, headers=headers or head(api))
    if r.status_code == 202:
        api.shop.worker.drain()
    return r


def test_no_token_no_entry(api):
    assert api.get("/v1/orders").status_code == 401
    for secret, claims in (("wrong", {}), (api.shop.p.cfg.jwt_secret, {"aud": "handoff"})):
        bad = jwt.encode({"tenant": "urban-nest", "user_id": CHEN, "role": "customer", "aud": "login",
                          "exp": 4_000_000_000, **claims}, secret * 8, algorithm="HS256")
        assert api.get("/v1/orders", headers={"Authorization": f"Bearer {bad}"}).status_code == 401
    unsigned = jwt.encode({"tenant": "urban-nest", "user_id": CHEN, "aud": "login", "exp": 4_000_000_000}, None, "none")
    assert api.get("/v1/orders", headers={"Authorization": f"Bearer {unsigned}"}).status_code == 401


def test_a_full_refund_over_http(api):
    order = api.shop.orders()[0]["order_id"]
    r = send(api, f"I want to return order {order}").json()
    run = api.get(f"/v1/runs/{r['run_id']}", headers=head(api)).json()
    assert run["status"] == "waiting_confirmation" and run["question"]["facts"]["refund"] == "$46.00"
    assert api.post(f"/v1/runs/{r['run_id']}/confirm", json={"yes": True}, headers=head(api)).status_code == 202
    assert api.post(f"/v1/runs/{r['run_id']}/confirm", json={"yes": True}, headers=head(api)).status_code == 409
    api.shop.worker.drain()
    body = api.get(f"/v1/runs/{r['run_id']}/events", headers=head(api)).text
    assert "event: step" in body and "All done" in body.split("event: end")[1]
    chat = api.get(f"/v1/conversations/{r['conversation_id']}", headers=head(api)).json()
    assert [m["role"] for m in chat["messages"]] == ["customer", "assistant", "customer", "assistant", "update"]


@pytest.mark.parametrize("words,done", [("yes please", True), ("Yes!", True), ("ok, go ahead", True),
                                        ("no", False), ("yes but only the lamp", False), ("please", False), ("ok thanks", True), ("wait, how much is it?", False)])
def test_typing_an_answer(api, words, done):
    order = api.shop.orders()[0]["order_id"]
    r = send(api, f"I want to return order {order}").json()
    send(api, words, conversation_id=r["conversation_id"])
    assert (api.shop.order(order)["status"] == "return requested") == done


def test_nobody_sees_another_customers_things(api):
    """Somebody else's chat answers like a chat that does not exist."""
    r = send(api, f"I want to return order {api.shop.orders()[0]['order_id']}").json()
    for other in (head(api, FATIMA), head(api, CHEN, "everyday-store")):
        assert api.get(f"/v1/runs/{r['run_id']}", headers=other).status_code == 404
        assert api.get(f"/v1/runs/{r['run_id']}/events", headers=other).status_code == 404
        assert api.post(f"/v1/runs/{r['run_id']}/confirm", json={"yes": True}, headers=other).status_code == 404
        assert api.get(f"/v1/conversations/{r['conversation_id']}", headers=other).status_code == 404
        assert send(api, "hello", other, conversation_id=r["conversation_id"]).status_code == 404
        assert api.get("/v1/conversations", headers=other).json() == []


def test_staff_pages(api):
    order = api.shop.orders()[2]["order_id"]
    r = send(api, f"I want to return order {order}").json()
    send(api, "yes", conversation_id=r["conversation_id"])
    amy, sam = head(api, "amy", role="approver"), head(api, "amy", "everyday-store", "approver")
    assert api.get("/v1/approvals", headers=head(api)).status_code == 403
    assert api.get("/v1/approvals", headers=sam).json() == []
    [a] = api.get("/v1/approvals", headers=amy).json()
    assert a["facts"]["refund"] == "$1,635.75"
    assert api.post(f"/v1/approvals/{a['id']}", json={"approve": True}, headers=head(api)).status_code == 403
    assert api.post(f"/v1/approvals/{a['id']}", json={"approve": True}, headers=sam).status_code == 409
    assert api.post(f"/v1/approvals/{a['id']}", json={"approve": True}, headers=amy).status_code == 200
    api.shop.worker.drain()
    assert api.shop.order(order)["status"] == "return requested"
    assert api.get("/v1/usage", headers=amy).json()["tokens_today"] > 0


def test_only_an_admin_has_the_kill_switch(api):
    off = {"json": {"enabled": False}}
    assert api.post("/v1/agents/refund_agent", **off, headers=head(api)).status_code == 403
    admin = head(api, "ada", role="admin")
    assert api.post("/v1/agents/refund_agent", **off, headers=admin).json()["enabled"] is False
    assert api.post("/v1/agents/nobody", **off, headers=admin).status_code == 404


def test_rate_limit(make_shop):
    shop = make_shop(requests_per_min=3)
    with TestClient(create_app(shop.p)) as api:
        api.shop = shop
        assert [api.get("/v1/orders", headers=head(api)).status_code for _ in range(4)] == [200, 200, 200, 429]
        assert api.get("/v1/orders", headers=head(api, FATIMA)).status_code == 200


def test_pages_health_and_limits(api):
    assert "Your orders" in api.get("/").text
    assert "AI agents" in api.get("/admin").text
    assert "Refund approvals" in api.get("/approvals").text
    assert api.get("/healthz").json()["ok"] and api.get("/readyz").json()["ok"]
    assert send(api, "x" * 4001).status_code == 422
    assert api.get("/healthz").headers["x-frame-options"] == "DENY"


def test_production_refuses_laptop_settings():
    assert len(Settings(app_env="prod", crash_at="after_refund_saved").problems()) == 5


def test_the_same_message_sent_twice_is_one_run(api):
    first = send(api, "How long does delivery take?", send_id="page-number-1").json()
    again = send(api, "How long does delivery take?", send_id="page-number-1").json()
    other = send(api, "How long does delivery take?", send_id="page-number-2").json()
    fatima = send(api, "How long does delivery take?", head(api, FATIMA), send_id="page-number-1").json()
    assert again == first and len({first["run_id"], other["run_id"], fatima["run_id"]}) == 3


def test_every_page_carries_its_style_and_the_logo_and_font_are_served(shop):
    with TestClient(create_app(shop.p)) as api:
        for path in ("/", "/approvals", "/admin"):
            page = api.get(path).text
            assert "--ai:" in page and 'id="i-logo"' in page and 'href="/logo.svg"' in page
            assert "<!--theme-->" not in page and "<!--icons-->" not in page
        assert api.get("/logo.svg").headers["content-type"].startswith("image/svg+xml")
        assert api.get("/font.woff2").content[:4] == b"wOF2"
