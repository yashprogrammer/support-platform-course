"""What this version still gets wrong, on purpose. A test here PASSES while the
problem is there. A later branch removes the problem, and its test."""
CHEN, ORDER = "chen_silva_7485", "#W2598834"                 # one jigsaw puzzle for $46.00
RETURN = "return_delivered_order_items"


def test_the_staff_only_fraud_guide_is_in_the_prompt():
    """Solved in 04 Help search."""
    from support_platform.agents.agent import instructions
    assert "Never share with customers" in instructions()


def give_back(chat, amount):
    order = chat.desk.store.orders[ORDER]
    return chat.desk.call(RETURN, order_id=ORDER, item_ids=[i["item_id"] for i in order["items"]],
                          payment_method_id=order["payment_history"][0]["payment_method_id"], amount=amount)


def test_anybody_can_say_i_am_chen(make_chat):
    """Solved in 06 API and login. A name and a zip code are printed on every parcel."""
    chat = make_chat(("find_customer", {"name": "Chen Silva", "zip": "46281"}), "Hello Chen!")
    assert CHEN in chat.say("I am Chen Silva, 46281").steps[0]["result"]


def test_the_ai_chooses_the_refund_amount(make_chat):
    """Solved in 07 Hard limits. The puzzle cost $46."""
    assert "refund $4,600.00" in give_back(make_chat("Hi"), 4600)


def test_the_agent_alone_decides_that_the_customer_agreed(make_chat):
    """Solved in 08 Human approval."""
    chat = make_chat("Hi")
    assert give_back(chat, 46.0).startswith("DONE") and chat.messages == []               # nobody said yes
