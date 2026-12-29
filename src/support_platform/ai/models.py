"""The model gateway: every model call goes through here. Nothing else in the
platform knows a provider's name.

  fallback   try the next model when one fails or is too slow
  breaker    skip a model for a while after repeated failures
  A/B test   send a share of conversations to a challenger, and keep each
             conversation on the same side
  budget     reserve tokens BEFORE the call, in one atomic step, so parallel
             calls cannot overspend
  cached     note how much of each prompt the provider had read before. It
             bills those tokens at a fraction of the price, but only while the
             beginning stays the same: so rules first, customer facts last

`gateway:<model>` sends the call to an OpenAI-compatible gateway instead
(MODEL_GATEWAY_URL): AgentCore Gateway on AWS, or Bifrost on any cloud. The
budget stays here, because neither gives us a daily limit per shop.
"""
from __future__ import annotations

import contextvars
import hashlib
import logging
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from langchain.chat_models import init_chat_model
from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from ..core import keys
from ..core.clock import now
from ..core.config import Settings
from ..core.ports import Put, Table
from ..core.tenants import TENANTS
from ..core.text import plain

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class Scope:
    """Who pays for the current call. Set by the engine, never by a model."""
    tenant: str
    conversation_id: str
    run_id: str = ""


scope: contextvars.ContextVar[Scope | None] = contextvars.ContextVar("scope", default=None)


class BudgetSpent(Exception):
    """The shop used up its tokens for today."""


class NoModel(Exception):
    """Every model in the list failed."""


@dataclass
class Route:
    models: list[str]                      # main first, then the fallbacks
    challenger: str = ""
    percent: int = 0

    def pick(self, conversation_id: str) -> list[str]:
        side = int(hashlib.sha256(conversation_id.encode()).hexdigest(), 16) % 100
        if self.challenger and side < self.percent:
            return [self.challenger, *self.models]
        return self.models


@dataclass
class Breaker:
    limit: int = 3
    pause: float = 30
    failures: dict[str, int] = field(default_factory=dict)
    until: dict[str, float] = field(default_factory=dict)

    def open(self, model: str) -> bool:
        return self.until.get(model, 0) > time.monotonic()

    def record(self, model: str, ok: bool) -> None:
        self.failures[model] = 0 if ok else self.failures.get(model, 0) + 1
        if self.failures[model] >= self.limit:
            self.until[model], self.failures[model] = time.monotonic() + self.pause, 0


def make_model(name: str, cfg: Settings) -> BaseChatModel:
    if name.startswith("fake"):
        from .fake import FakeSupportModel
        return FakeSupportModel(name=name)
    # An OpenAI model that thinks first refuses a temperature, so it is one or the other.
    backups = [m.strip() for m in f"{cfg.model_fallback},{cfg.decision_backup}".split(",")]
    effort = cfg.backup_effort if cfg.backup_effort and name in backups else cfg.model_effort
    thinks = effort not in ("", "none") and name.startswith(("openai:", "gateway:"))
    extra = ({} if thinks else {"temperature": 0}) | ({"reasoning_effort": effort} if effort else {})
    if name.startswith("gateway:"):
        from langchain_openai import ChatOpenAI
        return ChatOpenAI(model=name.split(":", 1)[1], base_url=cfg.model_gateway_url,
                          api_key=cfg.model_gateway_key or "none", timeout=cfg.model_timeout,
                          max_retries=1, **extra)
    # Groq answers so fast that its limit is tokens per minute. It then asks us to wait,
    # mostly under a second, and the client does that. One retry is not enough.
    retries = 6 if name.startswith("groq:") else 1
    return init_chat_model(name, timeout=cfg.model_timeout, max_retries=retries, **extra)


def _letters(m: BaseMessage) -> int:
    """The length of a message. A picture counts like a page of text, not like its file size."""
    if isinstance(m.content, str):
        return len(m.content)
    return sum(6_000 if part.get("type") == "image_url" else len(str(part)) for part in m.content if isinstance(part, dict))


class ModelGateway:
    def __init__(self, table: Table, cfg: Settings, factory=None):
        self.table, self.cfg, self.breaker = table, cfg, Breaker()
        self.factory = factory or (lambda name: make_model(name, cfg))
        self.cache: dict[str, BaseChatModel] = {}
        backups = [m.strip() for m in cfg.model_fallback.split(",") if m.strip()]
        self.routes = {
            "supervisor": Route([cfg.model_supervisor or cfg.model, *backups], cfg.model_ab, cfg.model_ab_percent),
            "specialist": Route([cfg.model_specialist or cfg.model, *backups], cfg.model_ab, cfg.model_ab_percent)}

    def model(self, route: str) -> GatewayModel:
        """A normal LangChain chat model, with everything above built in."""
        return GatewayModel(gateway=self, route=route)

    def _get(self, name: str) -> BaseChatModel:
        if name not in self.cache:
            self.cache[name] = self.factory(name)
        return self.cache[name]

    # ------------------------------------------------------------ budget
    @staticmethod
    def _day() -> str:
        return "TOKENS#" + datetime.fromtimestamp(now(), UTC).strftime("%Y-%m-%d")

    def spent(self, tenant: str) -> int:
        return (self.table.get(keys.shop(tenant), self._day()) or {}).get("used", 0)

    def _reserve(self, tenant: str, amount: int) -> None:
        if not self.table.increment(keys.shop(tenant), self._day(), "used", amount,
                                    ceiling=self.cfg.daily_token_budget):
            raise BudgetSpent(tenant)

    # ------------------------------------------------------------ calling
    def call(self, route: str, messages: list[BaseMessage], bound: dict, **kw) -> AIMessage:
        who = scope.get() or Scope("platform", "none")
        guess = sum(map(_letters, messages)) // 4 + 1_000
        self._reserve(who.tenant, guess)
        used, errors = 0, []
        try:
            for name in self.routes[route].pick(who.conversation_id):
                if self.breaker.open(name):
                    errors.append(f"{name}: paused")
                    continue
                start = time.monotonic()
                try:
                    model = self._get(name)
                    if bound:
                        model = model.bind_tools(**bound)
                    reply = model.invoke(messages, **kw)
                except Exception as e:  # noqa: BLE001 - try the next model
                    log.warning("model %s failed: %s", name, e)
                    self.breaker.record(name, False)
                    errors.append(f"{name}: {type(e).__name__}")
                    continue
                self.breaker.record(name, True)
                usage = reply.usage_metadata or {}
                used, cached = usage.get("total_tokens") or guess, (usage.get("input_token_details") or {}).get("cache_read") or 0
                self._note(who, route, name, used, cached, time.monotonic() - start, errors,
                           usage.get("output_tokens") or 0)
                if who.tenant in TENANTS and TENANTS[who.tenant].evaluation:
                    self._keep(who, messages)
                return reply.model_copy(update={
                    "content": plain(reply.content), "tool_calls": plain(reply.tool_calls)})
            raise NoModel("; ".join(errors))
        finally:
            self.table.increment(keys.shop(who.tenant), self._day(), "used", used - guess)

    def _note(self, who: Scope, route: str, name: str, used: int, cached: int, seconds: float, errors: list,
              written: int = 0) -> None:
        """One line per call: enough to compare the two sides of an A/B test."""
        self.table.write(Put({
            "pk": keys.run(who.tenant, who.run_id or "none"), "sk": f"MODEL#{keys.new_id('m')}",
            "route": route, "model": name, "tokens": used, "cached": cached, "written": written, "seconds": round(seconds, 3),
            "skipped": errors, "at": now()}, force=True))

    def _keep(self, who: Scope, messages: list[BaseMessage]) -> None:
        """Only for the evaluation shop: what the model read, word for word. The
        evaluation proves with it that no private data was sent."""
        text = "\n".join(f"{m.content} {getattr(m, 'tool_calls', '')}" for m in messages)
        for i in range(0, len(text), 90_000):                     # a DynamoDB item has a size limit
            self.table.write(Put({"pk": keys.run(who.tenant, who.run_id or "none"), "sk": f"PROMPT#{keys.new_id('p')}",
                                  "text": text[max(0, i - 200):i + 90_000]}, force=True))    # overlap: a cut hides nothing


class GatewayModel(BaseChatModel):
    """Looks like any LangChain model, so agents and middleware just work."""

    gateway: Any
    route: str
    bound: dict = {}
    disable_streaming: bool = True     # replies are checked before anyone sees them

    @property
    def _llm_type(self) -> str:
        return "model-gateway"

    def bind_tools(self, tools, **kwargs):
        return self.model_copy(update={"bound": {"tools": tools, **kwargs}})

    def _generate(self, messages, stop=None, run_manager=None, **kw):
        reply = self.gateway.call(self.route, messages, self.bound, **({"stop": stop} if stop else {}))
        return ChatResult(generations=[ChatGeneration(message=reply)])
