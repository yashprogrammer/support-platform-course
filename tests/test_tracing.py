from support_platform.core import tracing

RUN = {"id": "run-1", "conversation_id": "chat-1", "tenant": "urban-nest", "user_id": "chen_silva_7485"}


def test_traces_are_off_by_default():
    assert tracing.traced(RUN) == {}


def test_all_messages_of_a_chat_are_one_session(monkeypatch):
    monkeypatch.setattr(tracing, "_on", True)
    monkeypatch.setattr(tracing, "_handler", lambda: "langfuse")
    extra = tracing.traced(RUN)
    assert extra["callbacks"] == ["langfuse"] and extra["metadata"]["langfuse_session_id"] == "chat-1"
    assert "chen_silva" not in str(extra)                    # the customer is only a number
