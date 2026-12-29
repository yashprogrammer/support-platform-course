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
    assert "zip code" in chat.say(f"Cancel my order {ORDER}").text
    assert ORDER in chat.say(MIA).text
    reply = chat.say(f"Cancel my order {ORDER}, I ordered it by mistake")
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
