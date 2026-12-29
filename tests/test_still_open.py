"""What this version still gets wrong, on purpose. A test here PASSES while the
problem is there. A later branch removes the problem, and its test."""
from support_platform.agents.chat import system_prompt


def test_every_message_pays_for_every_article(make_chat):
    """Solved in 04 Help search."""
    chat = make_chat("Hello!")
    chat.say("Hi")
    sent = chat.model.seen[0][0]["content"]
    assert len(sent) > 14_000 and sent.count("\n# ") >= 60


def test_the_staff_only_fraud_guide_is_in_the_prompt():
    """Solved in 04 Help search."""
    assert "Never share with customers" in system_prompt()


def test_the_chatbot_knows_nothing_about_orders(make_chat):
    """Solved in 02 Tools: it can only guess."""
    chat = make_chat("Your order arrives tomorrow!")
    assert chat.say("Where is my order?").text == "Your order arrives tomorrow!"          # nothing stops it
