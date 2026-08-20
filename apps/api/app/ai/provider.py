"""
The provider contract (PRD §8) — what the AI layer needs from a model, and
nothing more.

    AIProvider
    ├── AnthropicProvider   (app/ai/anthropic_provider.py)
    └── OpenRouterProvider  (app/ai/openrouter_provider.py)

Three calls, chosen because they are the three shapes the product actually
uses: a tool-using turn that streams, a structured parse, and a streamed
document. `app/ai/copilot.py`, `broadcast.py` and `reports.py` depend on this
and never on a vendor SDK, which is what lets the whole layer be tested
without a network and what makes swapping the provider an environment
variable rather than a refactor.

**The model is an assistant, not the safety authority.** Nothing reachable
through this interface computes a Crush Risk Score, a time-to-critical, or any
other number the system acts on: those come from `app/risk.py` and
`app/interventions.py`, which have no dependency on this module in either
direction. A provider can fail, hallucinate, or be absent entirely and the
deterministic safety path is unchanged — that is a property of the dependency
graph, not of anyone remembering to be careful.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol, TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)


class AIUnavailable(RuntimeError):
    """No usable credentials, or the provider declined to serve us.

    Carries a message meant for an operator rather than a stack trace: it
    names what to set and where. Every provider failure that an operator can
    do something about is normalised into this, so the API can answer 503 with
    a reason instead of 500 with an apology.
    """


# ---------------------------------------------------------------------------
# Tools — provider-neutral (PRD §8.1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolSpec:
    """One tool, described once and rendered per provider.

    `parameters` is plain JSON Schema, written out explicitly rather than
    derived from the handler's signature. For a safety system that is the
    right trade: the tool surface a model is handed is a contract, and a
    contract should be readable in one place instead of inferred from
    decorators. `tests/test_ai_layer.py` pins the explicit schema against the
    one the Anthropic SDK derives from the same function, so the two cannot
    drift apart unnoticed.

    `handler` is the async callable that runs it. Whether a tool changes
    anything is a property of the handler, not of this record — the two
    state-changing tools return a proposal and perform no effect, which is
    where PRD §8.1's approval gate lives.
    """

    name: str
    description: str
    parameters: dict[str, Any]
    handler: Callable[..., Awaitable[str]]

    def anthropic(self) -> dict[str, Any]:
        return {"name": self.name, "description": self.description, "input_schema": self.parameters}

    def openai(self) -> dict[str, Any]:
        """OpenAI-compatible shape, which is what OpenRouter normalises to."""
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.parameters},
        }


# ---------------------------------------------------------------------------
# Turn events — the normalised stream every provider emits
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    input: dict[str, Any]


@dataclass(frozen=True)
class ToolOutcome:
    id: str
    name: str
    result: Any


@dataclass(frozen=True)
class TurnEvent:
    """One normalised event from a copilot turn.

    The SSE endpoint, the dashboard and the tests all consume this rather than
    a vendor's event types, so the wire protocol is defined here instead of
    inherited from whichever provider happens to be configured. Two providers
    with very different stream formats produce the same six kinds.
    """

    kind: str  # "text" | "thinking" | "tool_use" | "tool_result" | "done" | "error"
    text: str = ""
    tool: Optional[ToolCall] = None
    outcome: Optional[ToolOutcome] = None
    usage: dict[str, int] = field(default_factory=dict)


# ---------------------------------------------------------------------------
# The provider interface
# ---------------------------------------------------------------------------


class AIProvider(Protocol):
    """What `AIClient` selects between. Implementations own their transport,
    their auth, and the translation of their own stream into `TurnEvent`s."""

    #: Short identifier used in logs, `/v1/ai/status`, and the portal.
    key: str

    @property
    def model(self) -> str: ...

    @property
    def available(self) -> bool:
        """True when credentials are configured. A fast local check, never a
        network call — an unavailable AI layer must not make the server slow
        to start or slow to answer `/v1/ai/status`."""
        ...

    @property
    def unavailable_reason(self) -> Optional[str]:
        """Why not, in words an operator can act on: which variable, set where."""
        ...

    def stream_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        instruction: Optional[str] = None,
    ) -> AsyncIterator[TurnEvent]: ...

    async def parse(self, prompt: str, schema: type[T], site: str, instruction: Optional[str] = None) -> T: ...

    def stream_text(self, prompt: str, site: str, instruction: Optional[str] = None) -> AsyncIterator[str]: ...


def schema_of(model: type[BaseModel]) -> dict[str, Any]:
    """A Pydantic model as a strict JSON Schema, inlined.

    `$defs`/`$ref` are resolved away because strict structured-output modes
    across providers do not agree on whether references are supported, and a
    schema that is rejected at request time is a worse failure than a slightly
    larger one. `additionalProperties: false` and a complete `required` list
    are what "strict" means to both providers.
    """
    raw = model.model_json_schema()
    defs = raw.pop("$defs", {})
    return _inline(raw, defs)


def _inline(node: Any, defs: dict[str, Any]) -> Any:
    if isinstance(node, dict):
        ref = node.get("$ref")
        if isinstance(ref, str) and ref.startswith("#/$defs/"):
            target = defs.get(ref.split("/")[-1], {})
            merged = {**_inline(target, defs), **{k: v for k, v in node.items() if k != "$ref"}}
            return merged
        out = {k: _inline(v, defs) for k, v in node.items()}
        if out.get("type") == "object" and "properties" in out:
            out.setdefault("additionalProperties", False)
            out["required"] = sorted(out["properties"])
        return out
    if isinstance(node, list):
        return [_inline(item, defs) for item in node]
    return node
