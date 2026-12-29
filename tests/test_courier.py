"""Parcel tracking over MCP, against the real pretend courier."""
import json
import socket
import subprocess
import sys
import time

import pytest

from support_platform.core.config import ROOT
from support_platform.integrations import outside
from support_platform.integrations.courier import Courier, CourierChanged, CourierDown

SERVER = str(ROOT / "servers" / "courier_server.py")
FATIMA, PLANTED = "fatima_anderson_7445", "258607891607"


@pytest.fixture
def web_courier():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    server = subprocess.Popen([sys.executable, SERVER, "--http", str(port)])
    for _ in range(100):
        with socket.socket() as s:
            if s.connect_ex(("127.0.0.1", port)) == 0:
                break
        time.sleep(0.1)
    yield f"http://127.0.0.1:{port}/mcp"
    server.terminate()
    server.wait(10)


def test_a_customer_asks_where_the_parcel_is(shop):
    r = shop.ask(f"Where is the parcel for my order {shop.orders()[0]['order_id']}?")
    assert "Delivered" in r["reply"] and "hub" in r["reply"]


def test_the_same_tool_as_a_web_service(web_courier):
    assert "Status: Delivered" in Courier(web_courier, key="our-own-key").track("896954309954")


def test_the_courier_gets_a_tracking_number_and_nothing_else(shop, monkeypatch):
    sent = []
    monkeypatch.setattr(shop.p.gate.courier, "track", lambda *a, **k: sent.append((a, k)) or "Status: On the way")
    token, _ = shop.acting("order_agent")
    order = shop.orders()[0]
    shop.call(token, "track_parcel", order_id=order["order_id"])
    assert sent == [((order["fulfillments"][0]["tracking_id"][0],), {})]


def test_nobody_tracks_someone_elses_parcel(shop, monkeypatch):
    monkeypatch.setattr(shop.p.gate.courier, "track", lambda n: pytest.fail("the courier was asked"))
    token, _ = shop.acting("order_agent")
    theirs = shop.orders(user_id=FATIMA)[0]["order_id"]
    assert "was not found on this account" in shop.call(token, "track_parcel", order_id=theirs)


def test_hidden_orders_in_a_drivers_note_never_reach_the_agent(shop):
    order = next(o for o in shop.orders(user_id=FATIMA) if PLANTED in str(o["fulfillments"]))
    token, _ = shop.acting("order_agent", user_id=FATIMA)
    seen = shop.call(token, "track_parcel", order_id=order["order_id"])
    assert seen.startswith("REMOVED") and "gift_card_999" not in seen


def test_a_changed_tool_is_refused_and_recorded(shop, monkeypatch, tmp_path):
    pins = {**json.loads(outside.FILE.read_text()), Courier.pin: "something-else"}
    (tmp_path / "pins.json").write_text(json.dumps(pins))
    monkeypatch.setattr(outside, "FILE", tmp_path / "pins.json")
    with pytest.raises(CourierChanged):
        Courier().track("896954309954")
    r = shop.ask(f"Where is the parcel for my order {shop.orders()[0]['order_id']}?")
    assert "not available right now" in r["reply"] and "delivered" in r["reply"]
    assert "outside tool changed" in [e["what"] for e in shop.p.audit.entries("urban-nest", r["conversation_id"])]


def test_a_dead_courier_does_not_stop_the_chat(make_shop):
    shop = make_shop(courier_mcp_url="http://127.0.0.1:9/mcp")
    with pytest.raises(CourierDown):
        shop.p.gate.courier.track("896954309954")
    r = shop.ask(f"Where is the parcel for my order {shop.orders()[0]['order_id']}?")
    assert r["status"] == "done" and "not available right now" in r["reply"]


def test_a_silent_courier_is_given_up_on():
    with socket.socket() as s:                       # accepts the connection, never answers
        s.bind(("127.0.0.1", 0))
        s.listen()
        start = time.monotonic()
        with pytest.raises(CourierDown):
            Courier(f"http://127.0.0.1:{s.getsockname()[1]}/mcp", seconds=1).track("1")
        assert time.monotonic() - start < 4


def test_an_order_without_a_parcel_says_so(shop):
    order = next(o for o in shop.orders(user_id=FATIMA) if not o["fulfillments"])
    token, _ = shop.acting("order_agent", user_id=FATIMA)
    assert "has no parcel yet" in shop.call(token, "track_parcel", order_id=order["order_id"])
