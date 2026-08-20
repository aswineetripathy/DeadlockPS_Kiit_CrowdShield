"""
The OpenRouter provider — a free model instead of a paid API key.

OpenRouter exposes an OpenAI-compatible `POST /api/v1/chat/completions`, so
this speaks that protocol directly over `httpx` rather than pulling in another
SDK. Three reasons: `httpx` is already a dependency; the whole surface used
here is four request fields and three response shapes; and the tool loop is
something this file should own explicitly, because a copilot that silently
stops calling tools is a failure worth being able to read.

**Model choice.** `OPENROUTER_MODEL` picks it; the default lives in
`config.yaml`, currently `nvidia/nemotron-3-super-120b-a12b:free` — verified
against OpenRouter's live catalogue as free, and supporting `tools`,
`tool_choice`, `response_format` and `structured_outputs`, which are exactly
the three capabilities this layer needs. Note that **`openai/gpt-oss-120b:free`
does not exist**: the 120B GPT-OSS is paid-only. `openai/gpt-oss-20b:free` is
the smaller free fallback; it calls tools reliably but tended to describe a
proposal rather than call the tool that makes one. See docs/AI_LAYER.md §3.

**What differs from Anthropic, and why it is fine.** No prompt caching (the
venue brief is re-sent each turn — free models cost nothing, so the caching
that matters on a paid key does not matter here), and `effort` becomes
`reasoning_effort` clamped to the three levels these models accept. The tool
*contract* is identical: same six tools, same schemas, same proposal gate.

**The model is still not the safety authority.** Nothing here computes a CRS
or a TTC, and nothing here can act — the two state-changing tools return
proposals, exactly as under Anthropic. A provider swap cannot move that
boundary because the boundary is in `app/ai/tools.py`, which neither provider
touches.
"""

from __future__ import annotations

import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Any, Optional, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from app.ai.provider import AIUnavailable, ToolCall, ToolOutcome, ToolSpec, TurnEvent, schema_of
from app.config import AIConfig

logger = logging.getLogger("crowdshield.ai")

T = TypeVar("T", bound=BaseModel)

#: Anthropic's five effort levels collapse onto the three these models take.
_EFFORT = {"low": "low", "medium": "medium", "high": "high", "xhigh": "high", "max": "high"}


class OpenRouterProvider:
    key = "openrouter"

    def __init__(
        self,
        cfg: AIConfig,
        system: str,
        api_key: Optional[str] = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ):
        self.cfg = cfg
        self.system = system
        self._api_key = api_key or os.environ.get("OPENROUTER_API_KEY") or ""
        # A transport seam, so the tests drive the *real* streaming parser,
        # tool loop and error handling against scripted OpenRouter responses.
        # Faking one layer higher would test the fake.
        self._transport = transport
        self._client: Optional[httpx.AsyncClient] = None

    @property
    def model(self) -> str:
        """`OPENROUTER_MODEL` wins over the configured default, so a model can
        be swapped without touching the repository."""
        return os.environ.get("OPENROUTER_MODEL") or self.cfg.openrouter.model

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    @property
    def unavailable_reason(self) -> Optional[str]:
        if not self.available:
            return (
                "no OpenRouter credentials are configured — set OPENROUTER_API_KEY "
                "in the server's environment (a free key from openrouter.ai is enough "
                f"for the default model, {self.cfg.openrouter.model})"
            )
        return None

    def require(self) -> None:
        reason = self.unavailable_reason
        if reason is not None:
            raise AIUnavailable(f"AI layer unavailable: {reason}")

    # -- Transport ---------------------------------------------------------

    @property
    def client(self) -> httpx.AsyncClient:
        self.require()
        if self._client is None:
            self._client = httpx.AsyncClient(
                transport=self._transport,
                base_url=self.cfg.openrouter.base_url,
                timeout=httpx.Timeout(self.cfg.openrouter.timeout_seconds, connect=10.0),
                headers={
                    "Authorization": f"Bearer {self._api_key}",
                    "Content-Type": "application/json",
                    # Attribution headers OpenRouter asks for. Not secrets, and
                    # not required — a missing one costs nothing but a name on
                    # a leaderboard.
                    "HTTP-Referer": self.cfg.openrouter.referer,
                    "X-Title": self.cfg.openrouter.title,
                },
            )
        return self._client

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
            self._client = None

    def _messages(self, messages: list[dict[str, Any]], instruction: Optional[str]) -> list[dict[str, Any]]:
        """System first, then the volatile instruction, then the thread.

        Two system messages rather than one concatenated string keeps the
        stable brief byte-identical between turns — OpenRouter caches for some
        upstream providers on an exact-prefix basis too, and it costs nothing
        to stay cache-friendly for the ones that do.
        """
        head: list[dict[str, Any]] = [{"role": "system", "content": self.system}]
        if instruction:
            head.append({"role": "system", "content": instruction})
        return head + messages

    def _body(self, site: str, **extra: Any) -> dict[str, Any]:
        return {
            "model": self.model,
            "max_tokens": getattr(self.cfg.max_tokens, site),
            "reasoning_effort": _EFFORT.get(getattr(self.cfg.effort, site), "medium"),
            **extra,
        }

    # -- The three calls ---------------------------------------------------

    async def stream_turn(
        self,
        messages: list[dict[str, Any]],
        tools: list[ToolSpec],
        instruction: Optional[str] = None,
    ) -> AsyncIterator[TurnEvent]:
        """One copilot turn: request, stream, execute any tools, repeat.

        The loop is explicit because the interesting failure is a quiet one —
        a model that answers without calling a tool has, under this system
        prompt, made something up, and the visible trace is what surfaces
        that. Every tool call and result is emitted as it happens.
        """
        self.require()
        by_name = {spec.name: spec for spec in tools}
        thread = self._messages(messages, instruction)
        usage: dict[str, int] = {}

        for _ in range(self.cfg.copilot_max_iterations):
            body = self._body(
                "copilot",
                messages=thread,
                tools=[spec.openai() for spec in tools],
                tool_choice="auto",
                stream=True,
            )
            text_parts: list[str] = []
            calls: dict[int, dict[str, Any]] = {}
            finish = "stop"

            async for chunk in self._stream(body):
                if (chunk_usage := chunk.get("usage")):
                    usage = _usage(chunk_usage)
                choice = (chunk.get("choices") or [{}])[0]
                if choice.get("finish_reason"):
                    finish = choice["finish_reason"]
                delta = choice.get("delta") or {}
                if (reasoning := delta.get("reasoning")):
                    yield TurnEvent(kind="thinking", text=str(reasoning))
                if (content := delta.get("content")):
                    text_parts.append(content)
                    yield TurnEvent(kind="text", text=content)
                for fragment in delta.get("tool_calls") or []:
                    index = fragment.get("index", 0)
                    call = calls.setdefault(index, {"id": "", "name": "", "arguments": ""})
                    if fragment.get("id"):
                        call["id"] = fragment["id"]
                    function = fragment.get("function") or {}
                    if function.get("name"):
                        call["name"] = function["name"]
                    # Arguments arrive as a JSON string in fragments and are
                    # only parsable once the whole string has landed.
                    if function.get("arguments"):
                        call["arguments"] += function["arguments"]

            if finish != "tool_calls" or not calls:
                break

            assistant: dict[str, Any] = {
                "role": "assistant",
                "content": "".join(text_parts) or None,
                "tool_calls": [
                    {
                        "id": call["id"] or f"call_{index}",
                        "type": "function",
                        "function": {"name": call["name"], "arguments": call["arguments"] or "{}"},
                    }
                    for index, call in sorted(calls.items())
                ],
            }
            thread.append(assistant)

            for index, call in sorted(calls.items()):
                call_id = call["id"] or f"call_{index}"
                arguments, parse_error = _arguments(call["arguments"])
                yield TurnEvent(kind="tool_use", tool=ToolCall(id=call_id, name=call["name"], input=arguments))
                result = await _run(by_name.get(call["name"]), call["name"], arguments, parse_error)
                yield TurnEvent(
                    kind="tool_result", outcome=ToolOutcome(id=call_id, name=call["name"], result=result)
                )
                thread.append({"role": "tool", "tool_call_id": call_id, "content": result})
        else:
            logger.warning("copilot turn hit the %d-iteration cap", self.cfg.copilot_max_iterations)

        yield TurnEvent(kind="done", usage=usage)

    async def parse(self, prompt: str, schema: type[T], site: str, instruction: Optional[str] = None) -> T:
        """Structured output via `response_format: json_schema` with
        `strict: true` (PRD §8.2).

        Validated against the Pydantic model afterwards regardless: strict
        mode is enforced by the upstream provider where it exists, and
        "enforcement varies by provider" is OpenRouter's own wording. A schema
        the model ignored must fail here, not three layers downstream.

        In practice free models honour the *schema* and decorate the
        *envelope* — a code fence, a stray brace. `_json_object` unwraps that
        before validation; validation itself is unchanged.
        """
        self.require()
        body = self._body(
            site,
            messages=self._messages([{"role": "user", "content": prompt}], instruction),
            response_format={
                "type": "json_schema",
                "json_schema": {"name": schema.__name__, "strict": True, "schema": schema_of(schema)},
            },
        )
        payload = await self._post(body)
        content = _content(payload)
        finish = _finish(payload)
        if not content:
            raise AIUnavailable(f"the model returned no {schema.__name__} ({finish})")
        try:
            return schema.model_validate_json(_json_object(content))
        except ValidationError as exc:
            # A truncated reply and a wrong one need different fixes — raise
            # the ceiling versus change the model or the prompt — and the
            # generic message sends an operator to the wrong one. Free models
            # reach the cap by degenerating into padding rather than by having
            # a lot to say, so this is the likelier failure of the two.
            if finish == "length":
                raise AIUnavailable(
                    f"the model hit its output cap before finishing its {schema.__name__} "
                    f"(ai.max_tokens.{site} = {getattr(self.cfg.max_tokens, site)}) — the reply was cut off, not wrong"
                ) from exc
            raise AIUnavailable(
                f"the model's {schema.__name__} did not match the schema: {exc.error_count()} field(s) wrong"
            ) from exc

    async def stream_text(self, prompt: str, site: str, instruction: Optional[str] = None) -> AsyncIterator[str]:
        """A long document, streamed (PRD §8.4)."""
        self.require()
        body = self._body(site, messages=self._messages([{"role": "user", "content": prompt}], instruction), stream=True)
        async for chunk in self._stream(body):
            delta = ((chunk.get("choices") or [{}])[0].get("delta")) or {}
            if (content := delta.get("content")):
                yield content

    # -- HTTP --------------------------------------------------------------

    async def _post(self, body: dict[str, Any]) -> dict[str, Any]:
        try:
            response = await self.client.post("/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise _connection_error(exc) from exc
        _raise_for_status(response.status_code, response.text)
        payload = response.json()
        _raise_for_payload(payload)
        return payload

    async def _stream(self, body: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        """Server-Sent Events from the chat-completions endpoint.

        OpenRouter emits `: ` comment lines as keep-alives and terminates with
        `data: [DONE]`; an upstream failure can also arrive as a well-formed
        200 whose payload is an `error` object, which is why that is checked
        per chunk rather than only on the status code.
        """
        try:
            async with self.client.stream("POST", "/chat/completions", json=body) as response:
                if response.status_code >= 400:
                    _raise_for_status(response.status_code, (await response.aread()).decode("utf-8", "replace"))
                async for line in response.aiter_lines():
                    if not line or line.startswith(":"):
                        continue
                    if not line.startswith("data: "):
                        continue
                    data = line[6:].strip()
                    if data == "[DONE]":
                        return
                    try:
                        chunk = json.loads(data)
                    except ValueError:
                        continue  # a partial or non-JSON frame is not worth failing a turn over
                    _raise_for_payload(chunk)
                    yield chunk
        except httpx.HTTPError as exc:
            raise _connection_error(exc) from exc


# ---------------------------------------------------------------------------
# Tool execution and error translation
# ---------------------------------------------------------------------------


def _arguments(raw: str) -> tuple[dict[str, Any], Optional[str]]:
    """Parse a tool call's accumulated argument string.

    Never raises: a model that emits malformed JSON should get a tool error it
    can read and retry from, not take the turn down with it.
    """
    if not raw.strip():
        return {}, None
    try:
        parsed = json.loads(raw)
    except ValueError as exc:
        return {}, f"arguments were not valid JSON: {exc}"
    return (parsed, None) if isinstance(parsed, dict) else ({}, "arguments were not a JSON object")


async def _run(spec: Optional[ToolSpec], name: str, arguments: dict[str, Any], parse_error: Optional[str]) -> str:
    """Execute one tool, turning any failure into a result the model can read.

    A tool that raises must not end the turn. The model asked a question, the
    answer is "that did not work and here is why", and it can recover — which
    is the same reason `is_error` exists on the Anthropic side.
    """
    if parse_error is not None:
        return json.dumps({"error": parse_error})
    if spec is None:
        return json.dumps({"error": f"unknown tool '{name}'"})
    try:
        return await spec.handler(**arguments)
    except TypeError as exc:
        return json.dumps({"error": f"wrong arguments for {name}: {exc}"})
    except Exception as exc:  # noqa: BLE001 - a tool failure is data, not a crash
        logger.warning("copilot tool %s failed: %s", name, exc)
        return json.dumps({"error": f"{name} failed: {exc}"})


def _content(payload: dict[str, Any]) -> str:
    message = ((payload.get("choices") or [{}])[0].get("message")) or {}
    return message.get("content") or ""


def _json_object(content: str) -> str:
    """The JSON object inside a response that decorated it.

    `strict: true` is meant to make this unnecessary, and on a paid endpoint
    it does. Free models are the ones this provider exists for, and the two
    verified against OpenRouter's catalogue both break it, differently:
    `openai/gpt-oss-20b:free` fences the object in ```json, and
    `nvidia/nemotron-3-super-120b-a12b:free` emits a stray `{` ahead of it and
    trailing blank lines after. Both send well-formed JSON inside the
    decoration. Losing a citizen's incident report — or an evacuation
    broadcast — to a code fence would be the wrong trade.

    Only the *extraction* is lenient. The caller still validates what comes
    out against the Pydantic model, so a model that genuinely ignored the
    schema still fails, and fails here rather than downstream.

    Returns `content` unchanged when no object can be found, so the caller's
    error says what actually arrived.
    """
    decoder = json.JSONDecoder()
    for index, char in enumerate(content):
        if char != "{":
            continue
        try:
            value, end = decoder.raw_decode(content, index)
        except ValueError:
            continue  # a stray brace before the real object, e.g. Nemotron's
        if isinstance(value, dict):
            return content[index:end]
    return content


def _finish(payload: dict[str, Any]) -> str:
    return str(((payload.get("choices") or [{}])[0]).get("finish_reason", "no choices"))


def _usage(usage: dict[str, Any]) -> dict[str, int]:
    return {
        key: int(value)
        for key, value in usage.items()
        if key in ("prompt_tokens", "completion_tokens", "total_tokens") and isinstance(value, (int, float))
    }


def _raise_for_status(status: int, body: str) -> None:
    """HTTP failures an operator can act on become `AIUnavailable`; the rest
    are left to surface as themselves."""
    if status < 400:
        return
    detail = _detail(body)
    if status in (401, 403):
        raise AIUnavailable(
            "AI layer unavailable: OpenRouter rejected these credentials — check OPENROUTER_API_KEY"
        )
    if status == 402:
        raise AIUnavailable(
            "AI layer unavailable: OpenRouter reports insufficient credit — the configured model may not be free"
        )
    if status == 404:
        raise AIUnavailable(
            f"AI layer unavailable: OpenRouter does not have that model — check OPENROUTER_MODEL ({detail})"
        )
    if status == 429:
        raise AIUnavailable("AI layer rate-limited by OpenRouter — retry in a moment")
    if status >= 500:
        raise AIUnavailable(f"AI layer unavailable: OpenRouter returned {status} — {detail}")
    raise AIUnavailable(f"AI layer unavailable: OpenRouter returned {status} — {detail}")


def _raise_for_payload(payload: Any) -> None:
    """An upstream failure can arrive as a 200 with an `error` object in it."""
    if isinstance(payload, dict) and isinstance(payload.get("error"), dict):
        error = payload["error"]
        raise AIUnavailable(
            f"AI layer unavailable: OpenRouter reported {error.get('code', 'an error')} — "
            f"{error.get('message', 'no detail')}"
        )


def _detail(body: str) -> str:
    try:
        parsed = json.loads(body)
    except ValueError:
        return body[:200]
    if isinstance(parsed, dict) and isinstance(parsed.get("error"), dict):
        return str(parsed["error"].get("message", ""))[:200]
    return body[:200]


def _connection_error(exc: httpx.HTTPError) -> AIUnavailable:
    return AIUnavailable(f"AI layer unreachable — could not reach OpenRouter ({type(exc).__name__})")
