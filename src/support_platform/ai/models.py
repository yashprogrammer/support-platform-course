"""The AI models. The agents ask for "supervisor" or "specialist", so only this
file knows which model that is. We call one provider directly: if it is down,
the chat is down."""
from __future__ import annotations

from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel

from ..core.config import Settings


def make_model(name: str, cfg: Settings) -> BaseChatModel:
    if name.startswith("fake"):
        from .fake import FakeSupportModel
        return FakeSupportModel(name=name)
    # An OpenAI model that thinks first refuses a temperature, so it is one or the other.
    thinks = cfg.model_effort not in ("", "none") and name.startswith("openai:")
    extra = ({} if thinks else {"temperature": 0}) | ({"reasoning_effort": cfg.model_effort} if cfg.model_effort else {})
    # Groq answers so fast that its limit is tokens per minute. It then asks us to wait,
    # mostly under a second, and the client does that. One retry is not enough.
    return init_chat_model(name, timeout=cfg.model_timeout, max_retries=6 if name.startswith("groq:") else 2, **extra)


class Models:
    def __init__(self, cfg: Settings, factory=None):
        self.cfg = cfg
        self.factory = factory or (lambda name: make_model(name, cfg))

    def model(self, route: str) -> BaseChatModel:
        """The same model for every route, so far."""
        return self.factory(self.cfg.model)
