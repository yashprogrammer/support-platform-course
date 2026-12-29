"""A person takes over a chat, answers in it, and gives it back."""
from test_api import CHEN, FATIMA, head, send

from support_platform.ai.checks import Checks, SupportRules

URBAN, EVERYDAY = "urban-nest", "everyday-store"


def chat(api, cid, who=None):
    return api.get(f"/v1/conversations/{cid}", headers=who or head(api)).json()


def test_from_the_customer_to_a_person_and_back(api):
    amy = head(api, "amy", role="approver")
    first = send(api, "I want to talk to a human").json()
    cid = first["conversation_id"]
    assert chat(api, cid)["person"] is True
    [t] = api.get("/v1/tickets", headers=amy).json()
    assert t["customer"] == "Chen Silva" and t["waiting"] and t["conversation_id"] == cid

    # The assistant is quiet now: the message is kept, and no run starts.
    quiet = send(api, "Are you there?", conversation_id=cid)
    assert quiet.status_code == 202 and quiet.json()["run_id"] is None
    assert chat(api, cid)["messages"][-1]["text"] == "Are you there?"

    assert api.post(f"/v1/tickets/{cid}/reply", json={"text": "Hello, Amy here."}, headers=amy).status_code == 200
    last = chat(api, cid)["messages"][-1]
    assert (last["role"], last["by"], last["text"]) == ("staff", "Amy", "Hello, Amy here.")
    assert [t["waiting"] for t in api.get("/v1/tickets", headers=amy).json()] == [False]
    assert [m["role"] for m in api.get(f"/v1/tickets/{cid}", headers=amy).json()["messages"]][-2:] == ["customer", "staff"]

    assert api.post(f"/v1/tickets/{cid}/close", headers=amy).status_code == 200
    assert api.get("/v1/tickets", headers=amy).json() == [] and chat(api, cid)["person"] is False
    assert send(api, "How long is the warranty?", conversation_id=cid).json()["run_id"]


def test_the_customer_decides_too(api):
    cid = send(api, "How long is the warranty?").json()["conversation_id"]
    assert api.post(f"/v1/conversations/{cid}/person", headers=head(api)).json() == {"person": True}
    assert send(api, "It is about my sofa", conversation_id=cid).json()["run_id"] is None
    assert api.post(f"/v1/conversations/{cid}/assistant", headers=head(api)).json() == {"person": False}
    assert send(api, "What is your return policy?", conversation_id=cid).json()["run_id"]


def test_only_the_shops_own_team_sees_the_chat(api):
    cid = send(api, "I want to talk to a human").json()["conversation_id"]
    for other, code in ((head(api), 403), (head(api, FATIMA), 403), (head(api, "ada", role="admin"), 403),
                        (head(api, "amy", EVERYDAY, "approver"), 409)):
        assert api.get(f"/v1/tickets/{cid}", headers=other).status_code == code
        assert api.post(f"/v1/tickets/{cid}/reply", json={"text": "hi"}, headers=other).status_code == code
        assert api.post(f"/v1/tickets/{cid}/close", headers=other).status_code == code
    assert api.post(f"/v1/conversations/{cid}/assistant", headers=head(api, FATIMA)).status_code == 404
    private = send(api, "How long is the warranty?").json()["conversation_id"]        # nobody asked for a person
    assert api.get(f"/v1/tickets/{private}", headers=head(api, "amy", role="approver")).status_code == 409


def test_a_message_sent_twice_to_a_person_is_kept_once(api):
    cid = send(api, "I want to talk to a human").json()["conversation_id"]
    for _ in range(2):
        assert send(api, "My order is late", conversation_id=cid, send_id="page-number-1").status_code == 202
    assert [m["text"] for m in chat(api, cid)["messages"]].count("My order is late") == 1


def test_staff_cannot_chat_as_a_customer(api):
    for role in ("approver", "senior_approver", "admin"):
        r = send(api, "Which size do I wear?", head(api, "amy", role=role))
        assert r.status_code == 403 and "signed in as staff" in r.json()["detail"]
    assert api.shop.table.query(f"T#{URBAN}", "TICKET#") == []


def test_the_gift_card_balance(api):
    user = api.shop.user()
    want = [f"${m['balance']:,.2f}" for m in user["payment_methods"].values() if m["source"] == "gift_card"]
    assert want and [c["balance"] for c in api.get("/v1/gift-cards", headers=head(api)).json()] == want
    assert api.get("/v1/gift-cards", headers=head(api, "amy", role="approver")).json() == []


def test_the_assistant_later_knows_what_was_said(api):
    """The next run is told what the person and the customer agreed."""
    cid = send(api, "I want to talk to a human").json()["conversation_id"]
    send(api, "The lamp is blue", conversation_id=cid)
    amy = head(api, "amy", role="approver")
    api.post(f"/v1/tickets/{cid}/reply", json={"text": "We will send a green lamp."}, headers=amy)
    api.post(f"/v1/tickets/{cid}/close", headers=amy)
    run = api.shop.p.runs.start(URBAN, CHEN, "What now?", api.shop.p.runs.conversation(URBAN, CHEN, cid))
    told = str(api.shop.p.engine._briefing(run))
    assert "A colleague told the customer: We will send a green lamp." in told
    assert "The customer told a colleague: The lamp is blue" in told


# ---------------------------------------------------------------- several questions in one message
def test_several_questions_in_one_message(shop):
    r = shop.ask("How long is the warranty? What is your return policy?")
    assert r["outcome"] == "resolved"
    checked = [e for e in shop.events(r, "check") if e["text"].startswith("evidence")]
    assert len(checked) == 2                                                             # one search and one check for each


def test_one_unknown_question_does_not_spoil_the_others(shop):
    r = shop.ask("How long is the warranty? Do you sell unicorn saddles in Japan?")
    assert r["outcome"] == "unsolved" and "24-month" in r["reply"]
    last = shop.table.query(f"T#{URBAN}#C#{r['conversation_id']}", "MSG#")[-1]
    assert last["offer_person"] and shop.table.query(f"T#{URBAN}", "TICKET#") == []       # offered, not decided for them


def test_no_ticket_unless_the_reply_promised_a_person(make_shop):
    class NeverHelped(SupportRules):
        def _resolution(self, s):
            return "person"
    shop = make_shop(checks=Checks(NeverHelped()))
    order = shop.orders()[0]["order_id"]
    r = shop.ask(f"What is in order {order}?")
    assert r["outcome"] == "unsolved" and shop.table.query(f"T#{URBAN}", "TICKET#") == []