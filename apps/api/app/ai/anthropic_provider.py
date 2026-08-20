"""
The Anthropic provider (PRD §8) — `claude-opus-5`, adaptive thinking, prompt
caching, and the SDK's tool runner.

Unchanged in substance from the single-provider implementation this was
extracted from; what moved is only that it now speaks `AIProvider` and takes
`ToolSpec`s instead of pre-decorated functions.

**Model and effort.** One model everywhere, with cost controlled per call site
by `output_config.effort` rather than by dropping to a weaker model: a
translation into a fixed structure runs at `low`, the copilot reasons at
`high`. Both live in `config.yaml`.

**The venue brief is cached.** Several thousand tokens of stable venue
description, identical on every call, carrying `cache_control: ephemeral` and
billed at roughly a tenth after the first request. Caching is a *prefix*
match, so the brief must be byte-identical between calls — see
`app/ai/brief.py`, which is deterministic for that reason and no other — and
anything volatile goes in a second system block after the breakpoint.
"""

from __future__ import annotations

import logging
import os
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any, Optional, TypeVar

from pydantic import BaseModel

from app.ai.provider import AIUnavailable, ToolCall, ToolOutcome, ToolSpec, TurnEvent
from app.config import AIConfig

logger = logging.getLogger("crowdshield.ai")

try:  # The SDK is a declared dependency; a missing install degrades rather than crashes.
    import anthropic

    _IMPORT_ERROR: Optional[str] = None
except ImportError as exc:  # pragma: no cover - exercised only on a broken install
    anthropic = None  # type: ignore[assignment]
    _IMPORT_ERROR = str(exc)

T = TypeVar("T", bound=BaseModel)

# `server-side-fallback-2026-07-01` + `fallbacks="default"` routes a safety
# refusal to a fallback model by category, so a crowd-safety question that
# trips a classifier degrades to an answer rather than to silence.
FALLBACK_BETA = "server-side-fallback-2026-07-01"


def credentials_present() -> bool:
    """True when *some* Anthropic credential source is configured.

    Deliberately generous: the SDK resolves an API key, an auth token, or an
    `ant auth login` profile on disk, and only the first two are visible as
    environment variables. Guessing wrong in the permissive direction is
    harmless — the call itself raises `AuthenticationError` and is reported as
    unavailable either way. Guessing wrong in the strict direction would tell
    an operator with working credentials that they have none.
    """
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return True
    profile = Path.home() / ".config" / "anthropic"
    return profile.is_dir() and any(profile.iterdir())


class AnthropicProvider:
    key = "anthropic"

    def __init__(self, cfg: AIConfig, system: str, api_key: Optional[str] = None):
        self.cfg = cfg
        self.system = system
        self._api_key = api_key
        self._client: Any = None

    @property
    def model(self) -> str:
        return self.cfg.model

    @property
    def available(self) -> bool:
        if anthropic is None:
            return False
        return bool(self._api_key) or credentials_present()

    @property
    def unavailable_reason(self) -> Optional[str]:
        if anthropic is None:
            return f"the `anthropic` package is not installed ({_IMPORT_ERROR})"
        if not self.available:
            return (
                "no Anthropic credentials are configured — set ANTHROPIC_API_KEY "
                "in the server's environment, or run `ant auth login`. To use a free "
                "model instead, set AI_PROVIDER=openrouter and OPENROUTER_API_KEY"
            )
        return None

    def require(self) -> None:
        reason = self.unavailable_reason
        if reason is not None:
            raise AIUnavailable(f"AI layer unavailable: {reason}")

    @property
    def client(self) -> Any:
        self.require()
        if self._client is None:
            self._client = (
                anthropic.AsyncAnthropic(api_key=self._api_key) if self._api_key else anthropic.AsyncAnthropic()
            )
        return self._client

    # -- Request shaping ---------------------------------------------------

    def _system_blocks(self, extra: Optional[str] = None) -> list[dict[str, Any]]:
        """The stable venue brief with a cache breakpoint on it, plus any
        per-call instruction *after* the breakpoint.

        Order matters: anything volatile before the breakpoint would
        invalidate the cached prefix on every request and quietly turn a 90%
        discount into full price. `usage.cache_read_input_tokens` on the
        response is how that stays checkable.
        """
        blocks: list[dict[str, Any]] = [
            {"type": "text", "text": self.system, "cache_control": {"type": "ephemeral"}}
        ]
        if extra:
            blocks.append({"type": "text", "text": extra})
        return blocks

    def _common(self, site: str) -> dict[str, Any]:
        return {
            "model": self.cfg.model,
            "thinking": {"type": "adaptive"},
            "output_config": {"effort": getattr(self.cfg.effort, site)},
            "betas": [FALLBACK_BETA],
            "fallbacks": "default",
        }

    # -- The three calls ---------------------------------------------------

    async def stream_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        instruction: Optional[str] = None,
    ) -> AsyncIterator[TurnEvent]:
        """One copilot turn, driven by the SDK's tool runner (PRD §8.1).

        The runner owns the request → execute → loop cycle; each iteration
        yields the stream for one model turn, which is where the text deltas
        and the tool-call trace come from. Approval is *not* handled here — a
        state-changing tool returns a proposal instead of performing the
        action, so there is no effect for a gate to intercept.

        `ToolSpec.handler` carries a real signature and docstring, so
        `beta_async_tool` derives the same schema the spec states explicitly —
        a test pins the two together.
        """
        self.require()
        runnable = [anthropic.beta_async_tool(spec.handler) for spec in tools]
        try:
            runner = self.client.beta.messages.tool_runner(
                max_tokens=self.cfg.max_tokens.copilot,
                system=self._system_blocks(instruction),
                messages=messages,
                tools=runnable,
                max_iterations=self.cfg.copilot_max_iterations,
                stream=True,
                **self._common("copilot"),
            )
            seen: dict[str, ToolCall] = {}
            usage: dict[str, int] = {}
            async for stream in runner:
                async for event in stream:
                    for turn_event in _translate(event, seen):
                        yield turn_event
                final = await stream.get_final_message()
                usage = _usage(final)
                for block in final.content:
                    if getattr(block, "type", None) == "tool_use":
                        seen[block.id] = ToolCall(id=block.id, name=block.name, input=dict(block.input))
                response = runner.generate_tool_call_response()
                if response is not None:
                    for outcome in _outcomes(response, seen):
                        yield TurnEvent(kind="tool_result", outcome=outcome)
            yield TurnEvent(kind="done", usage=usage)
        except Exception as exc:  # noqa: BLE001 - normalised into one wire event
            raise _translate_error(exc) from exc

    async def parse(self, prompt: str, schema: type[T], site: str, instruction: Optional[str] = None) -> T:
        """A structured, validated object rather than prose to regex (PRD §8.2).

        `output_format` and `output_config` are separate parameters on the
        Python SDK — PRD §8.2's sketch folds the schema into `output_config`,
        which is the raw-HTTP shape, not this one.
        """
        self.require()
        try:
            response = await self.client.messages.parse(
                max_tokens=getattr(self.cfg.max_tokens, site),
                system=self._system_blocks(instruction),
                messages=[{"role": "user", "content": prompt}],
                output_format=schema,
                model=self.cfg.model,
                thinking={"type": "adaptive"},
                output_config={"effort": getattr(self.cfg.effort, site)},
            )
        except Exception as exc:  # noqa: BLE001
            raise _translate_error(exc) from exc
        parsed = response.parsed_output
        if parsed is None:
            raise AIUnavailable(
                f"the model returned no parsable {schema.__name__} (stop_reason={response.stop_reason})"
            )
        return parsed

    async def stream_text(self, prompt: str, site: str, instruction: Optional[str] = None) -> AsyncIterator[str]:
        """A long document, streamed (PRD §8.4). Streaming is not decoration
        here: a 32k-token report on a non-streaming request is a good way to
        find the SDK's HTTP timeout."""
        self.require()
        try:
            async with self.client.messages.stream(
                max_tokens=getattr(self.cfg.max_tokens, site),
                system=self._system_blocks(instruction),
                messages=[{"role": "user", "content": prompt}],
                model=self.cfg.model,
                thinking={"type": "adaptive"},
                output_config={"effort": getattr(self.cfg.effort, site)},
            ) as stream:
                async for chunk in stream.text_stream:
                    yield chunk
        except Exception as exc:  # noqa: BLE001
            raise _translate_error(exc) from exc


# ---------------------------------------------------------------------------
# SDK event/error translation
# ---------------------------------------------------------------------------


def _translate(event: Any, seen: dict[str, ToolCall]) -> list[TurnEvent]:
    kind = getattr(event, "type", None)
    if kind == "content_block_delta":
        delta = event.delta
        if getattr(delta, "type", None) == "text_delta":
            return [TurnEvent(kind="text", text=delta.text)]
        if getattr(delta, "type", None) == "thinking_delta":
            return [TurnEvent(kind="thinking", text=delta.thinking)]
    elif kind == "content_block_start":
        block = event.content_block
        if getattr(block, "type", None) == "tool_use":
            call = ToolCall(id=block.id, name=block.name, input={})
            seen[block.id] = call
            return [TurnEvent(kind="tool_use", tool=call)]
    return []


def _outcomes(response: Any, seen: dict[str, ToolCall]) -> list[ToolOutcome]:
    """The runner's tool-result message, turned back into per-tool outcomes so
    the dashboard can show what each call actually returned — PRD §8.1's
    visible trace, which is what lets an audience see the copilot reading real
    state instead of confabulating it."""
    content = response.get("content") if isinstance(response, dict) else getattr(response, "content", None)
    outcomes: list[ToolOutcome] = []
    for block in content or []:
        block_type = block.get("type") if isinstance(block, dict) else getattr(block, "type", None)
        if block_type != "tool_result":
            continue
        use_id = block.get("tool_use_id") if isinstance(block, dict) else getattr(block, "tool_use_id", "")
        result = block.get("content") if isinstance(block, dict) else getattr(block, "content", None)
        call = seen.get(use_id)
        outcomes.append(ToolOutcome(id=use_id, name=call.name if call else "", result=result))
    return outcomes


def _usage(message: Any) -> dict[str, int]:
    usage = getattr(message, "usage", None)
    if usage is None:
        return {}
    return {
        field: int(value)
        for field in ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
        if isinstance(value := getattr(usage, field, None), int)
    }


def _translate_error(exc: Exception) -> Exception:
    """Turn an SDK failure into something an operator can act on.

    Auth and permission failures become `AIUnavailable` — they mean the same
    thing to a control room as a missing key, and answering them with a 500
    would say "the system is broken" about a configuration problem. Rate
    limits and outages stay distinct: those are worth retrying.
    """
    if anthropic is None:  # pragma: no cover
        return exc
    if isinstance(exc, (anthropic.AuthenticationError, anthropic.PermissionDeniedError)):
        return AIUnavailable(
            "AI layer unavailable: the Anthropic API rejected these credentials — "
            "check ANTHROPIC_API_KEY on the server"
        )
    if isinstance(exc, anthropic.RateLimitError):
        return AIUnavailable("AI layer rate-limited — retry in a moment")
    if isinstance(exc, anthropic.APIConnectionError):
        return AIUnavailable("AI layer unreachable — the server could not connect to the Anthropic API")
    return exc
