"""The AI gets labels. Real values stay in our code and on the customer's screen."""
import json

import pytest

from support_platform.core.redact import hide_typed
from support_platform.security.privacy import ORDER, SAVED, Vault, private_values
from support_platform.shop.shop import _one_line

URBAN = "urban-nest"
CHEN, FATIMA = "chen_silva_7485", "fatima_anderson_7445"


def vault(shop, user_id=CHEN):
    return Vault.open(shop.table, URBAN, user_id)


def secrets(shop, user_id=CHEN):
    return private_values(shop.user(user_id=user_id), shop.orders(user_id=user_id))


def spy(shop):
    """Everything the chat model and the decision checks are given."""
    seen, call = [], shop.p.models.call

    def models(route, messages, bound, **kw):
        seen.append("\n".join(f"{m.content} {getattr(m, 'tool_calls', '')}" for m in messages))
        return call(route, messages, bound, **kw)
    shop.p.models.call = models
    for m in shop.p.checks.models:
        real = m._classify
        object.__setattr__(m, "_classify", lambda state, q, real=real: seen.append(json.dumps(state)) or real(state, q))
    return seen


def test_no_private_value_reaches_an_outside_model(shop):
    seen = spy(shop)
    lamp = shop.orders()[0]["order_id"]
    r = shop.ask("Show me my profile and my orders")
    r = shop.ask(f"Where is order {lamp}?", conversation=shop.conversation(r))
    r = shop.ask(f"I want to return order {lamp}", conversation=shop.conversation(r))
    assert r["status"] == "waiting_confirmation"
    r = shop.answer(r)
    shop.ask("Is my address correct?", conversation=shop.conversation(r))              # reads the news too
    text = "\n".join(seen).lower()
    assert len(seen) > 10 and [v for v in secrets(shop) if v in text] == []


def test_the_customer_sees_real_values(shop):
    order = shop.orders()[0]
    r = shop.ask(f"I want to return order {order['order_id']}")
    v = vault(shop)
    paid_with = v.reveal(v.label(order["payment_history"][0]["payment_method_id"]))
    assert paid_with in r["question"]["facts"]["refund_to"]                             # "Visa ending 1234"
    reply = shop.answer(r)["reply"]
    assert paid_with in reply and "[" not in reply


def test_the_customer_gets_the_tracking_number_and_the_ai_gets_a_label(shop):
    order = next(o for o in shop.orders() if o["fulfillments"])
    number, = order["fulfillments"][0]["tracking_id"]
    label, v = f"[tracking number of order {order['order_id']}]", vault(shop)
    token, _ = shop.acting("order_agent")
    for tool in ("get_order_details", "track_parcel"):
        seen = shop.call(token, tool, order_id=order["order_id"])
        assert label in seen and number not in seen
    assert v.hide(f"Where is parcel {number}?") == f"Where is parcel {label}?"           # the customer typed it
    assert v.reveal(f"It is {label}.") == f"It is {number}."
    assert vault(shop, FATIMA).reveal(label) == label.strip("[]")                        # not somebody else's


def test_an_order_without_a_parcel_has_no_tracking_number(shop):
    order = next(o for o in shop.orders(user_id=FATIMA) if not o["fulfillments"])
    assert "tracking" not in vault(shop, FATIMA).order(order)


def test_a_new_field_in_the_database_stays_hidden(shop):
    order = {**shop.orders()[0], "date_of_birth": "1990-01-01", "gate_code": "4711"}
    seen = json.loads(vault(shop).order(order))
    assert set(seen) <= {*ORDER, "payment_history", "address", "tracking_number", "placed_at", "delivered_at"}
    assert set(seen["address"]) == {"label", "city", "same_as_saved_address"}


def test_labels_become_values_only_behind_the_gate(shop):
    token, run = shop.acting("order_agent", user_id=FATIMA)
    pending = next(o for o in shop.orders(user_id=FATIMA) if o["status"] == "pending")
    other = next(o for o in shop.orders(user_id=FATIMA) if o["address"] != pending["address"]
                 or o["order_id"] != pending["order_id"])
    said = shop.call(token, "modify_pending_order_address", order_id=pending["order_id"], address1="",
                     use_address=f"[address of order {other['order_id']}]", address2="Suite 641")
    got = shop.order(pending["order_id"])["address"]
    assert said.startswith("DONE") and got == {**other["address"], "address2": "Suite 641"}   # one part changed
    assert other["address"]["address1"] not in said and other["address"]["zip"] not in said


@pytest.mark.parametrize("label", ["[address of order #W0000001]", "[saved addres]"])
def test_an_unknown_label_changes_nothing(shop, label):
    token, _ = shop.acting("order_agent")
    before = shop.user()
    assert "NOT POSSIBLE" in shop.call(token, "modify_user_address", use_address=label, address1="")
    assert "Missing" in shop.call(token, "modify_user_address", address1="1 New Street", city="Denver")
    assert shop.user() == before


def test_the_same_label_means_each_customers_own_data(shop):
    mine, theirs = vault(shop), vault(shop, FATIMA)
    assert mine.reveal(SAVED) != theirs.reveal(SAVED)
    assert mine.reveal(f"[address of order {shop.orders(user_id=FATIMA)[0]['order_id']}]").startswith("address of")


def test_a_card_named_the_way_customers_do(shop):
    v = vault(shop, FATIMA)
    card = next((m for m in v.user["payment_methods"].values() if m["source"] == "credit_card"), None)
    if card:
        assert v.resolve({"payment_method_id": f"my Visa ending {card['last_four']}"})["payment_method_id"] == card["id"]
    assert v.resolve({"payment_method_id": "someone_elses_card"})["payment_method_id"] == "someone_elses_card"


def test_what_the_customer_types_is_cleaned():
    text = hide_typed("Card 4111 1111 1111 1111, me@example.com, 555-010-1234, 123-45-6789, "
                      "send it to 12 Oak Lane, item 4920090458, order #W1234567")
    assert "4111" not in text and "example.com" not in text and "555" not in text and "6789," not in text
    assert "12 Oak Lane" in text and "4920090458" in text and "#W1234567" in text          # still needed


def test_a_waiting_question_is_saved_by_number_only(shop):
    """What LangGraph saves, and what the traces show, has no real address."""
    pending = next(o for o in shop.orders(user_id=FATIMA) if o["status"] == "pending")
    r = shop.ask(f"Please cancel order {pending['order_id']}, I no longer need it", user_id=FATIMA)
    assert r["status"] == "waiting_confirmation" and r["question"]["summary"]
    state = shop.p.engine.team.supervisor.get_state({"configurable": {"thread_id": f"{URBAN}/{r['conversation_id']}"}})
    values = [i.value for i in state.interrupts]
    assert values == [{"plan": r["question"]["plan"]}]


@pytest.mark.parametrize("said", ["[saved address], Suite 77", "[saved address] with Suite 77", "[saved address] (Suite 77)",
                                  "[saved address], but to Suite 77", "Suite 77 at [saved address]", "[saved address], now Suite 77"])
def test_a_changed_suite_is_shown_as_one_address(shop, said):
    user = shop.user(user_id=FATIMA)
    home = {**user["address"], "address2": "Suite 398"}
    shown = Vault({**user, "address": home}, []).reveal(f"Order #W1 ships to {said}. Anything else?")
    assert shown == f"Order #W1 ships to {_one_line({**home, 'address2': 'Suite 77'})}. Anything else?"
    assert Vault({**user, "address": home}, []).reveal("To [saved address]. Suite 77 is new.") == f"To {_one_line(home)}. Suite 77 is new."


def test_after_a_change_the_agent_gets_the_label_of_the_new_address(shop):
    order = next(o for o in shop.orders(user_id=FATIMA) if o["status"] == "pending")
    token, _ = shop.acting("order_agent", user_id=FATIMA)
    said = shop.call(token, "modify_pending_order_address", order_id=order["order_id"], use_address="[saved address]",
                     address1="", address2="Suite 77")
    assert said.startswith("DONE") and f"[address of order {order['order_id']}]" in said and "[saved address]" not in said and "Suite 77" in said
