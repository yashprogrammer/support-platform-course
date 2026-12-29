"""A model that follows a script, so a test decides what "the AI" does."""
import pytest
from langchain_core.messages import AIMessage

from support_platform.agents.chat import Chat
from support_platform.core.config import Settings


class Script:
    """Each step is a tool call (name, arguments) or the text of an answer."""

    def __init__(self, *steps):
        self.steps, self.seen = list(steps), []


    def invoke(self, messages, *args, **kwargs):
        self.seen.append(messages)
        step = self.steps.pop(0) if self.steps else "Done."
        return AIMessage(step)


@pytest.fixture
def make_chat():
    """A chat with a scripted model, or with the offline model when no steps are given."""
    def make(*steps):
        return Chat(Settings(), model=Script(*steps) if steps else None)
    return make
