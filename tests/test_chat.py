"""The chat, without a real model."""
from support_platform.agents.chat import system_prompt


def test_it_answers_from_the_help_articles(make_chat):
    reply = make_chat().say("How long does the warranty last?")
    assert "month" in reply.text and reply.tokens > 100


def test_the_whole_conversation_is_sent_every_time(make_chat):
    chat = make_chat("Hello Mia!", "Your name is Mia.")
    chat.say("Hi, I am Mia")
    chat.say("What is my name?")
    assert [m["content"] for m in chat.model.seen[-1]][1:] == ["Hi, I am Mia", "Hello Mia!", "What is my name?"]
    assert chat.model.seen[-1][0]["content"] == system_prompt()
