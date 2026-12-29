"""The chat, without a real model."""
MIA, ORDER = "I am Mia Jackson, zip code 46227", "#W7807323"


def test_it_answers_from_the_help_articles(make_chat):
    reply = make_chat().say("How long does the warranty last?")
    assert reply.sources and reply.sources[0]["title"] in reply.text
    assert "month" in reply.text and reply.tokens > 100


def test_the_whole_conversation_is_sent_every_time(make_chat):
    chat = make_chat("Hello Mia!", "Your name is Mia.")
    chat.say("Hi, I am Mia")
    chat.say("What is my name?")
    assert [m.content for m in chat.messages] == ["Hi, I am Mia", "Hello Mia!", "What is my name?", "Your name is Mia."]


def test_a_customer_cancels_an_order(make_chat):
    chat = make_chat()
    reply = chat.say(f"{MIA}. Cancel my order {ORDER}, I ordered it by mistake")
    assert "All done" in reply.text and "$3,078.93" in reply.text
    order = chat.desk.store.orders[ORDER]
    assert (order["status"], order["cancel_reason"]) == ("cancelled", "ordered by mistake")


def test_an_impossible_change_is_explained_and_changes_nothing(make_chat):
    chat = make_chat("NOT POSSIBLE")
    before = chat.desk.store.orders[ORDER]
    answer = chat.desk.call("return_delivered_order_items", order_id=ORDER, item_ids=["1"], payment_method_id="x", amount=1.0)
    assert answer == f"NOT POSSIBLE: Order {ORDER} is 'pending'. Only a delivered order can be returned."
    assert chat.desk.store.orders[ORDER] is before


def test_each_new_shop_starts_fresh(make_chat):
    one, two = make_chat(), make_chat()
    one.desk.call("cancel_pending_order", order_id=ORDER, reason="no longer needed")
    assert (one.desk.store.orders[ORDER]["status"], two.desk.store.orders[ORDER]["status"]) == ("cancelled", "pending")


def test_find_customer_needs_the_right_zip_code_or_email(make_chat):
    store = make_chat().desk.store
    assert [u["user_id"] for u in store.find_customer("mia jackson", "46227")] == ["mia_jackson_2250"]
    assert [u["user_id"] for u in store.find_customer("Mia Jackson", email="MIA.jackson5798@example.com")] == ["mia_jackson_2250"]
    assert store.find_customer("Mia Jackson", "99999") == []


def test_the_supervisor_gives_the_work_to_the_right_agent(make_chat):
    chat = make_chat(("ask_refund_agent", {"request": "cancel it"}),
                     ("cancel_pending_order", {"order_id": ORDER, "reason": "no longer needed"}), "DONE", "It is cancelled.")
    reply = chat.say(f"{MIA}. Please cancel {ORDER}")
    assert reply.text == "It is cancelled." and [s["tool"] for s in reply.steps] == ["cancel_pending_order"]


def test_parcel_tracking_comes_from_the_courier(make_chat):
    """Starts the pretend courier in servers/ and talks to it over MCP."""
    desk = make_chat().desk
    assert desk.call("track_parcel", order_id="#W2598834").startswith("Status: Delivered\nLast seen: ")
    assert "has no parcel yet" in desk.call("track_parcel", order_id=ORDER)


def test_the_chat_goes_on_when_the_courier_is_down(make_chat):
    desk = make_chat().desk
    desk.courier.url = "http://127.0.0.1:9/mcp"
    assert "not available right now" in desk.call("track_parcel", order_id="#W2598834")
