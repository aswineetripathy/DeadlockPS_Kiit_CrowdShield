"""
Provider selection, and the seam everything else in `app/ai/` depends on.

    AIProvider
    ├── AnthropicProvider   — claude-opus-5, prompt caching, the SDK tool runner
    └── OpenRouterProvider  — an OpenAI-compatible free model over httpx

`AIClient` is a facade: it picks one provider from the environment and
delegates. `copilot.py`, `broadcast.py`, `reports.py` and `main.py` see the
same three methods they always have, which is why adding a second provider
changed none of them and none of the tool contracts.

**Selection** (`AI_PROVIDER`, and no credentials anywhere but the environment):

    AI_PROVIDER=openrouter   → OpenRouter, using OPENROUTER_API_KEY / OPENROUTER_MODEL
    AI_PROVIDER=anthropic    → Anthropic, using ANTHROPIC_API_KEY
    unset                    → whichever has credentials; Anthropic wins a tie

Unset is a convenience, not a guess: it picks a provider that can actually
work, and if neither can it reports *both* reasons, because "no credentials"
is more useful when it says which two things it looked for.

**Degradation is the same whatever is selected.** A missing key, a rejected
key, a rate limit, an unreachable host and an upstream 500 all become
`AIUnavailable`, which the API answers as 503 with the reason. Nothing here
can reach the risk engine, the intervention engine, or the approval boundary —
those modules do not import this one, in either direction, and no simulator
tick makes a call through it.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from typing import Any, Optional, TypeVar

from pydantic import BaseModel

from app.ai.anthropic_provider import AnthropicProvider, credentials_present as _anthropic_credentials
from app.ai.openrouter_provider import OpenRouterProvider
from app.ai.provider import AIProvider, AIUnavailable, ToolCall, ToolOutcome, ToolSpec, TurnEvent

logger = logging.getLogger("crowdshield.ai")

T = TypeVar("T", bound=BaseModel)

PROVIDERS = ("anthropic", "openrouter")

# Re-exported so the rest of the layer and its tests keep importing these from
# here, as they did when there was only one provider.
__all__ = ["AIClient", "AIProvider", "AIUnavailable", "ToolCall", "ToolOutcome", "ToolSpec", "TurnEvent", "PROVIDERS"]


def _requested() -> Optional[str]:
    """`AI_PROVIDER`, or the config default, normalised. `auto` means unset."""
    value = (os.environ.get("AI_PROVIDER") or "").strip().lower()
    return value if value in PROVIDERS else None


def select_provider(cfg: Any, system: str, api_key: Optional[str] = None) -> AIProvider:
    """Build the configured provider.

    Returns a provider even when it has no credentials — an unavailable
    provider is a first-class state that reports why, not an error to raise at
    startup. The server must come up and serve the risk engine regardless of
    whether anyone has configured a model.
    """
    requested = _requested() or (cfg.provider if cfg.provider in PROVIDERS else None)
    if requested == "openrouter":
        return OpenRouterProvider(cfg, system)
    if requested == "anthropic":
        return AnthropicProvider(cfg, system, api_key=api_key)

    # Unset: prefer whichever can actually work.
    if api_key or _anthropic_credentials():
        return AnthropicProvider(cfg, system, api_key=api_key)
    if os.environ.get("OPENROUTER_API_KEY"):
        return OpenRouterProvider(cfg, system)
    return AnthropicProvider(cfg, system, api_key=api_key)


class AIClient:
    """The seam. Holds one provider and forwards to it."""

    def __init__(self, cfg: Any, system: str, api_key: Optional[str] = None, provider: Optional[AIProvider] = None):
        self.cfg = cfg
        self.system = system
        self.provider: AIProvider = provider or select_provider(cfg, system, api_key)

    # -- Identity and availability ----------------------------------------

    @property
    def provider_key(self) -> str:
        return self.provider.key

    @property
    def model(self) -> str:
        return self.provider.model

    @property
    def available(self) -> bool:
        return self.provider.available

    @property
    def unavailable_reason(self) -> Optional[str]:
        reason = self.provider.unavailable_reason
        if reason is None or _requested() is not None:
            return reason
        # Nothing was explicitly selected and nothing worked, so name both
        # doors rather than only the one we happened to try.
        return (
            "no AI credentials are configured — set ANTHROPIC_API_KEY, or set "
            "AI_PROVIDER=openrouter with OPENROUTER_API_KEY for a free model"
        )

    def require(self) -> None:
        reason = self.unavailable_reason
        if reason is not None:
            raise AIUnavailable(f"AI layer unavailable: {reason}")

    def describe(self) -> str:
        state = "ready" if self.available else f"disabled — {self.unavailable_reason}"
        return f"{self.provider_key}:{self.model} {state}"

    # -- The three calls, forwarded ---------------------------------------

    async def stream_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        instruction: Optional[str] = None,
    ) -> AsyncIterator[TurnEvent]:
        self.require()
        async for event in self.provider.stream_turn(messages, tools, instruction):
            yield event

    async def parse(self, prompt: str, schema: type[T], site: str, instruction: Optional[str] = None) -> T:
        self.require()
        return await self.provider.parse(prompt, schema, site, instruction)

    async def stream_text(self, prompt: str, site: str, instruction: Optional[str] = None) -> AsyncIterator[str]:
        self.require()
        async for chunk in self.provider.stream_text(prompt, site, instruction):
            yield chunk

    async def aclose(self) -> None:
        closer = getattr(self.provider, "aclose", None)
        if closer is not None:
            await closer()
