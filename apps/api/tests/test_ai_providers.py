"""Provider selection, and the OpenRouter provider (PRD §8).

    AIProvider
    ├── AnthropicProvider
    └── OpenRouterProvider

Everything here drives the **real** provider code — the streaming parser, the
tool loop, the structured-output path, the error translation — against
scripted OpenRouter responses through an `httpx.MockTransport`. Faking one
layer higher would test the fake.

The load-bearing tests are the last two sections: that a proposal is still
unsent under a different provider, and that no AI failure of any kind can
reach the deterministic safety system. Swapping the model provider must not be
able to move either of those, and "must not" is worth asserting rather than
asserting confidence in.
"""

from __future__ import annotations

import json

import httpx
import pytest

from app.ai.anthropic_provider import AnthropicProvider
from app.ai.client import AIClient, select_provider
from app.ai.openrouter_provider import OpenRouterProvider, _EFFORT
from app.ai.provider import AIUnavailable, ToolSpec, schema_of
from app.ai.tools import build_tools
from app.schemas import BroadcastDraft, CopilotProposal
from tests.conftest import SCENARIO_PATH, build_pipeline


# ---------------------------------------------------------------------------
# Scripted OpenRouter responses
# ---------------------------------------------------------------------------


def sse(*chunks: dict) -> bytes:
    """An OpenRouter stream, including the keep-alive comment lines and the
    `[DONE]` terminator a real one carries."""
    body = ": OPENROUTER PROCESSING\n\n"
    for chunk in chunks:
        body += f"data: {json.dumps(chunk)}\n\n"
    return (body + "data: [DONE]\n\n").encode()


def delta(content: str = "", finish: str | None = None, tool_calls: list | None = None, **extra) -> dict:
    d: dict = {}
    if content:
        d["content"] = content
    if tool_calls is not None:
        d["tool_calls"] = tool_calls
    d.update(extra)
    return {"choices": [{"index": 0, "delta": d, "finish_reason": finish}]}


def provider(cfg, handler, api_key="sk-or-test") -> OpenRouterProvider:
    return OpenRouterProvider(cfg.ai, system="VENUE BRIEF", api_key=api_key,
                              transport=httpx.MockTransport(handler))


def replies(*bodies: bytes):
    """A handler that answers successive requests from a script, recording
    each request body so the test can assert what was actually sent."""
    sent: list[dict] = []
    remaining = list(bodies)

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, content=remaining.pop(0) if remaining else sse(delta(finish="stop")))

    handler.sent = sent  # type: ignore[attr-defined]
    return handler


class Ctx:
    """A copilot context that records what the tools did to it."""

    def __init__(self):
        self.calls: list[tuple] = []
        self.proposals: list[CopilotProposal] = []

    async def zone_state(self, zone_id):
        self.calls.append(("zone_state", zone_id))
        return {"zone_id": zone_id, "crs": 75.9, "level": "red"}

    async def venue_summary(self):
        self.calls.append(("venue_summary",))
        return {"zones": []}

    async def zone_history(self, zone_id, window):
        self.calls.append(("zone_history", zone_id, window))
        return {"samples": []}

    async def counterfactual(self, zone_id, actions):
        self.calls.append(("counterfactual", zone_id, actions))
        return {"delta": {"peak_pressure_pct": -88.0}}

    async def propose_broadcast(self, zone_id, intent, languages):
        p = CopilotProposal(kind="broadcast", zone_id=zone_id, summary=f"Announce: {intent}",
                            endpoint="/v1/broadcast/draft", payload={"zone_ids": [zone_id], "intent": intent})
        self.proposals.append(p)
        return p

    async def propose_marshals(self, zone_id, count):
        p = CopilotProposal(kind="marshals", zone_id=zone_id, summary=f"Send {count} marshals",
                            endpoint="/v1/tasks", payload={"zone_id": zone_id, "instruction": f"Send {count}"})
        self.proposals.append(p)
        return p


# ---------------------------------------------------------------------------
# Provider selection through the environment
# ---------------------------------------------------------------------------


def clean_env(monkeypatch):
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "OPENROUTER_API_KEY", "OPENROUTER_MODEL", "AI_PROVIDER"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr("app.ai.anthropic_provider.credentials_present", lambda: False)
    monkeypatch.setattr("app.ai.client._anthropic_credentials", lambda: False)


def test_ai_provider_env_var_selects_openrouter(cfg, monkeypatch):
    clean_env(monkeypatch)
    monkeypatch.setenv("AI_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    client = AIClient(cfg.ai, system="brief")
    assert client.provider_key == "openrouter"
    assert client.available


def test_ai_provider_env_var_selects_anthropic(cfg, monkeypatch):
    clean_env(monkeypatch)
    monkeypatch.setenv("AI_PROVIDER", "anthropic")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    assert AIClient(cfg.ai, system="brief").provider_key == "anthropic"


def test_an_unset_provider_picks_one_that_can_actually_work(cfg, monkeypatch):
    """Unset is a convenience, not a guess: it selects a provider with
    credentials rather than a default that cannot run."""
    clean_env(monkeypatch)
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    assert select_provider(cfg.ai, "brief").key == "openrouter"

    monkeypatch.setattr("app.ai.client._anthropic_credentials", lambda: True)
    assert select_provider(cfg.ai, "brief").key == "anthropic", "an explicit Anthropic key wins a tie"


def test_an_unrecognised_provider_name_falls_back_rather_than_crashing(cfg, monkeypatch):
    clean_env(monkeypatch)
    monkeypatch.setenv("AI_PROVIDER", "not-a-provider")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    # A typo must not take the server down; it degrades to the same auto path.
    assert AIClient(cfg.ai, system="brief").provider_key == "openrouter"


def test_openrouter_model_comes_from_the_environment_not_the_repository(cfg, monkeypatch):
    clean_env(monkeypatch)
    monkeypatch.setenv("AI_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-test")
    client = AIClient(cfg.ai, system="brief")
    # Whatever `config.yaml` currently defaults to. Pinning the literal string
    # here would pin the test to today's model choice, and which model is best
    # value on a free tier is a setting, not a contract.
    assert client.model == cfg.ai.openrouter.model

    override = "vendor/some-other-model:free"
    assert override != cfg.ai.openrouter.model, "the override must differ from the default to prove anything"
    monkeypatch.setenv("OPENROUTER_MODEL", override)
    assert AIClient(cfg.ai, system="brief").model == override


def test_no_credential_is_hard_coded_in_the_committed_config():
    """`config.yaml` is committed, so it must carry settings and never
    secrets. Naming the environment variables in a comment is the point;
    holding a value for one of them would not be.

    Checked structurally rather than by substring, so the documentation that
    tells an operator *which* variable to set does not trip it."""
    from pathlib import Path

    import yaml

    text = (Path(__file__).resolve().parents[3] / "config.yaml").read_text()
    for marker in ("sk-ant-", "sk-or-v1", "Bearer ", "ANTHROPIC_API_KEY=", "OPENROUTER_API_KEY="):
        assert marker not in text, f"{marker!r} looks like a credential in a committed file"

    secretish = ("key", "token", "secret", "password", "credential")

    def walk(node, path=""):
        if isinstance(node, dict):
            for name, value in node.items():
                # A credential is a *string* under a credential-shaped name.
                # `ai.max_tokens` is a mapping of integers and is not one.
                looks_secret = any(word in str(name).lower() for word in secretish)
                assert not (looks_secret and isinstance(value, str) and value.strip()), (
                    f"{path}{name} holds a string and is named like a credential"
                )
                walk(value, f"{path}{name}.")
        elif isinstance(node, list):
            for item in node:
                walk(item, path)

    walk(yaml.safe_load(text))


# ---------------------------------------------------------------------------
# 3. Missing API key
# ---------------------------------------------------------------------------


def test_openrouter_without_a_key_is_unavailable_and_says_which_one(cfg, monkeypatch):
    clean_env(monkeypatch)
    monkeypatch.setenv("AI_PROVIDER", "openrouter")
    client = AIClient(cfg.ai, system="brief")

    assert not client.available
    assert "OPENROUTER_API_KEY" in client.unavailable_reason
    assert cfg.ai.openrouter.model in client.unavailable_reason, "name the model a free key would buy"
    with pytest.raises(AIUnavailable):
        client.require()


async def test_a_missing_key_stops_the_call_before_any_request_is_made(cfg, monkeypatch):
    """No key must mean no socket. A provider that tried and failed would be
    slower and would log a network error for a configuration problem."""
    clean_env(monkeypatch)
    attempted = []
    p = OpenRouterProvider(cfg.ai, system="brief", api_key="",
                           transport=httpx.MockTransport(lambda r: attempted.append(r) or httpx.Response(200)))
    with pytest.raises(AIUnavailable):
        [e async for e in p.stream_turn([{"role": "user", "content": "hi"}], build_tools(Ctx()))]
    with pytest.raises(AIUnavailable):
        await p.parse("hi", BroadcastDraft, site="broadcast")
    assert attempted == []


# ---------------------------------------------------------------------------
# 5. Successful tool calling  ·  6. SSE streaming
# ---------------------------------------------------------------------------


async def test_a_streamed_turn_calls_a_tool_and_answers_from_its_result(cfg):
    """The whole loop: stream a tool call, execute it, feed the result back,
    stream the answer. Argument fragments arrive split across chunks, which is
    what a real stream does and the one place this is easy to get wrong."""
    turn_one = sse(
        delta(tool_calls=[{"index": 0, "id": "call_1", "type": "function",
                           "function": {"name": "get_zone_state", "arguments": '{"zone_'}}]),
        delta(tool_calls=[{"index": 0, "function": {"arguments": 'id": "Z05"}'}}]),
        delta(finish="tool_calls"),
    )
    turn_two = sse(
        delta("The East Corridor "),
        delta("is at CRS 76."),
        {**delta(finish="stop"), "usage": {"prompt_tokens": 900, "completion_tokens": 30, "total_tokens": 930}},
    )
    handler = replies(turn_one, turn_two)
    ctx = Ctx()
    p = provider(cfg, handler)

    events = [e async for e in p.stream_turn([{"role": "user", "content": "what's happening?"}], build_tools(ctx))]
    await p.aclose()

    assert [e.kind for e in events] == ["tool_use", "tool_result", "text", "text", "done"]
    assert events[0].tool.name == "get_zone_state"
    assert events[0].tool.input == {"zone_id": "Z05"}, "argument fragments must be reassembled before parsing"
    assert json.loads(events[1].outcome.result)["crs"] == 75.9
    assert "".join(e.text for e in events if e.kind == "text") == "The East Corridor is at CRS 76."
    assert events[-1].usage == {"prompt_tokens": 900, "completion_tokens": 30, "total_tokens": 930}
    assert ("zone_state", "Z05") in ctx.calls


async def test_the_tool_result_is_fed_back_in_the_openai_shape(cfg):
    """The second request must carry the assistant's `tool_calls` and a
    matching `role: tool` message keyed by `tool_call_id`, or the model has no
    idea what came back."""
    handler = replies(
        sse(delta(tool_calls=[{"index": 0, "id": "call_9", "type": "function",
                               "function": {"name": "get_venue_summary", "arguments": "{}"}}]),
            delta(finish="tool_calls")),
        sse(delta("done"), delta(finish="stop")),
    )
    p = provider(cfg, handler)
    [e async for e in p.stream_turn([{"role": "user", "content": "summary?"}], build_tools(Ctx()))]
    await p.aclose()

    second = handler.sent[1]["messages"]
    assistant = next(m for m in second if m["role"] == "assistant")
    assert assistant["tool_calls"][0]["id"] == "call_9"
    assert assistant["tool_calls"][0]["function"]["name"] == "get_venue_summary"
    tool_message = next(m for m in second if m["role"] == "tool")
    assert tool_message["tool_call_id"] == "call_9"


async def test_two_tools_in_one_turn_are_both_executed(cfg):
    handler = replies(
        sse(
            delta(tool_calls=[
                {"index": 0, "id": "a", "type": "function",
                 "function": {"name": "get_zone_state", "arguments": '{"zone_id":"Z05"}'}},
                {"index": 1, "id": "b", "type": "function",
                 "function": {"name": "query_history", "arguments": '{"zone_id":"Z04","window":"5m"}'}},
            ]),
            delta(finish="tool_calls"),
        ),
        sse(delta("both read"), delta(finish="stop")),
    )
    ctx = Ctx()
    p = provider(cfg, handler)
    events = [e async for e in p.stream_turn([{"role": "user", "content": "?"}], build_tools(ctx))]
    await p.aclose()

    assert [e.tool.name for e in events if e.kind == "tool_use"] == ["get_zone_state", "query_history"]
    assert ("zone_history", "Z04", "5m") in ctx.calls


async def test_the_request_carries_the_venue_brief_the_tools_and_the_model(cfg):
    handler = replies(sse(delta("hi"), delta(finish="stop")))
    p = provider(cfg, handler)
    [e async for e in p.stream_turn([{"role": "user", "content": "hi"}], build_tools(Ctx()), instruction="t = 21.5")]
    await p.aclose()

    body = handler.sent[0]
    assert body["model"] == cfg.ai.openrouter.model
    assert body["stream"] is True and body["tool_choice"] == "auto"
    assert [t["function"]["name"] for t in body["tools"]] == [
        "get_zone_state", "get_venue_summary", "query_history",
        "run_counterfactual", "draft_broadcast", "dispatch_marshals",
    ]
    assert body["messages"][0] == {"role": "system", "content": "VENUE BRIEF"}
    assert body["messages"][1]["content"] == "t = 21.5", "volatile context is its own message, after the brief"
    assert body["reasoning_effort"] == _EFFORT[cfg.ai.effort.copilot]


async def test_keep_alive_comments_and_partial_frames_do_not_break_the_stream(cfg):
    """A real OpenRouter stream carries `:` comment lines, and a truncated
    frame should be skipped rather than fail a turn."""
    body = (b": OPENROUTER PROCESSING\n\n"
            b'data: {"choices":[{"delta":{"content":"a"}}]}\n\n'
            b"data: {not json}\n\n"
            b'data: {"choices":[{"delta":{"content":"b"},"finish_reason":"stop"}]}\n\n'
            b"data: [DONE]\n\n")
    p = provider(cfg, replies(body))
    events = [e async for e in p.stream_turn([{"role": "user", "content": "hi"}], build_tools(Ctx()))]
    await p.aclose()
    assert "".join(e.text for e in events if e.kind == "text") == "ab"


async def test_reasoning_deltas_are_surfaced_separately_from_the_answer(cfg):
    p = provider(cfg, replies(sse(delta(reasoning="weighing options"), delta("answer"), delta(finish="stop"))))
    events = [e async for e in p.stream_turn([{"role": "user", "content": "hi"}], build_tools(Ctx()))]
    await p.aclose()
    assert [(e.kind, e.text) for e in events if e.kind in ("thinking", "text")] == [
        ("thinking", "weighing options"), ("text", "answer")
    ]


async def test_a_runaway_tool_loop_is_capped(cfg):
    """A model that calls a tool forever must end the turn, not the server."""
    always = sse(
        delta(tool_calls=[{"index": 0, "id": "x", "type": "function",
                           "function": {"name": "get_venue_summary", "arguments": "{}"}}]),
        delta(finish="tool_calls"),
    )
    p = provider(cfg, lambda request: httpx.Response(200, content=always))
    events = [e async for e in p.stream_turn([{"role": "user", "content": "?"}], build_tools(Ctx()))]
    await p.aclose()
    assert events[-1].kind == "done"
    assert sum(1 for e in events if e.kind == "tool_use") == cfg.ai.copilot_max_iterations


# -- Structured output ------------------------------------------------------


async def test_structured_output_is_requested_strictly_and_validated(cfg):
    draft = {
        "severity": "advisory",
        "languages": {"en": "Move toward the Assembly Ground gate."},
        "sms_short": {"en": "Move to Assembly Ground gate"},
        "pa_script": {"en": "Please move toward the Assembly Ground gate"},
        "rationale": "Names the exit and gives a direction.",
    }
    handler = replies()
    handler_response = httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(draft)},
                                                              "finish_reason": "stop"}]})
    sent: list[dict] = []

    def one(request):
        sent.append(json.loads(request.content))
        return handler_response

    p = provider(cfg, one)
    result = await p.parse("write it", BroadcastDraft, site="broadcast")
    await p.aclose()

    assert isinstance(result, BroadcastDraft) and result.languages["en"].startswith("Move toward")
    fmt = sent[0]["response_format"]
    assert fmt["type"] == "json_schema"
    assert fmt["json_schema"]["strict"] is True
    assert fmt["json_schema"]["schema"]["additionalProperties"] is False
    assert "$defs" not in json.dumps(fmt["json_schema"]["schema"]), "refs are inlined for strict-mode portability"


async def test_output_that_ignores_the_schema_fails_here_not_downstream(cfg):
    """"Enforcement varies by provider" is OpenRouter's own wording, so the
    schema is re-checked locally. A malformed draft must not reach an operator
    looking like a real one."""
    p = provider(cfg, lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": '{"severity": "nonsense"}'}, "finish_reason": "stop"}]}))
    with pytest.raises(AIUnavailable, match="did not match the schema"):
        await p.parse("write it", BroadcastDraft, site="broadcast")
    await p.aclose()


@pytest.mark.parametrize(
    "wrapper,label",
    [
        ("```json\n{body}\n```", "a Markdown code fence (openai/gpt-oss-20b:free does this)"),
        ("{{\n{body}\n \n \n", "a stray brace and trailing blank lines (nemotron-3-super does this)"),
        ("Here is the draft:\n{body}\nLet me know if you want changes.", "prose either side"),
    ],
)
async def test_a_decorated_envelope_does_not_lose_the_draft(cfg, wrapper, label):
    """Free models honour the schema and decorate the envelope.

    Both models this provider was verified against break `strict: true` in
    their own way, and both send well-formed JSON inside the decoration.
    Dropping an evacuation broadcast over a code fence is not a trade a safety
    system should make, so extraction is lenient — see `_json_object`.
    """
    draft = {
        "severity": "advisory",
        "languages": {"en": "Move toward the Assembly Ground gate."},
        "sms_short": {"en": "Move to Assembly Ground gate"},
        "pa_script": {"en": "Please move toward the Assembly Ground gate"},
        "rationale": "Names the exit and gives a direction.",
    }
    content = wrapper.format(body=json.dumps(draft))
    p = provider(cfg, lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}]}))
    result = await p.parse("write it", BroadcastDraft, site="broadcast")
    await p.aclose()
    assert result.languages["en"].startswith("Move toward"), label


async def test_leniency_about_the_envelope_is_not_leniency_about_the_schema(cfg):
    """The unwrapping must not become a way for bad content to get through:
    a fenced object that ignores the schema still fails."""
    p = provider(cfg, lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": '```json\n{"severity": "nonsense"}\n```'},
                     "finish_reason": "stop"}]}))
    with pytest.raises(AIUnavailable, match="did not match the schema"):
        await p.parse("write it", BroadcastDraft, site="broadcast")
    await p.aclose()


def test_json_object_extraction_is_exact():
    """Unit-level, because every structured-output call now goes through it."""
    from app.ai.openrouter_provider import _json_object

    assert _json_object('{"a": 1}') == '{"a": 1}'
    assert _json_object('```json\n{"a": 1}\n```') == '{"a": 1}'
    assert _json_object('{\n{"a": 1}\n \n') == '{"a": 1}'
    assert _json_object('note {"a": {"b": [1, 2]}} end') == '{"a": {"b": [1, 2]}}'
    # Nothing object-shaped: hand the original back so the error names what came.
    assert _json_object("no json here") == "no json here"
    assert _json_object("[1, 2, 3]") == "[1, 2, 3]", "a bare array is not the object a schema wants"


async def test_a_truncated_reply_says_so_rather_than_blaming_the_schema(cfg):
    """`finish_reason: length` and a schema violation need opposite fixes —
    raise the ceiling, or change the model. Reporting a cut-off reply as
    "1 field wrong" sends an operator to the wrong one, and free models reach
    the cap by degenerating into padding, so this is the likelier of the two.
    """
    p = provider(cfg, lambda r: httpx.Response(200, json={
        "choices": [{"message": {"content": '{"severity": "advisory", "languages": {"en": "Move'},
                     "finish_reason": "length"}]}))
    with pytest.raises(AIUnavailable, match="cut off, not wrong"):
        await p.parse("write it", BroadcastDraft, site="broadcast")
    await p.aclose()


def test_schema_inlining_produces_a_strict_portable_schema():
    schema = schema_of(BroadcastDraft)
    assert schema["additionalProperties"] is False
    assert set(schema["required"]) == set(schema["properties"])
    assert "$defs" not in schema


# ---------------------------------------------------------------------------
# 4. OpenRouter failure
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "status,body,expected",
    [
        (401, {"error": {"message": "no auth"}}, "OPENROUTER_API_KEY"),
        (402, {"error": {"message": "insufficient credits"}}, "insufficient credit"),
        (404, {"error": {"message": "no such model"}}, "OPENROUTER_MODEL"),
        (429, {"error": {"message": "slow down"}}, "rate-limited"),
        (503, {"error": {"message": "upstream down"}}, "503"),
    ],
)
async def test_http_failures_become_reasons_an_operator_can_act_on(cfg, status, body, expected):
    p = provider(cfg, lambda r: httpx.Response(status, json=body))
    with pytest.raises(AIUnavailable, match=expected):
        await p.parse("hi", BroadcastDraft, site="broadcast")
    await p.aclose()


async def test_an_error_arriving_as_a_200_is_still_a_failure(cfg):
    """OpenRouter can report an upstream failure in a well-formed 200. Reading
    only the status code would turn that into an empty answer."""
    p = provider(cfg, lambda r: httpx.Response(200, json={"error": {"code": 502, "message": "provider offline"}}))
    with pytest.raises(AIUnavailable, match="provider offline"):
        await p.parse("hi", BroadcastDraft, site="broadcast")
    await p.aclose()


async def test_a_mid_stream_error_frame_ends_the_turn_cleanly(cfg):
    body = (b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
            b'data: {"error":{"code":500,"message":"upstream exploded"}}\n\n')
    p = provider(cfg, replies(body))
    with pytest.raises(AIUnavailable, match="upstream exploded"):
        [e async for e in p.stream_turn([{"role": "user", "content": "hi"}], build_tools(Ctx()))]
    await p.aclose()


async def test_an_unreachable_host_is_reported_as_unreachable(cfg):
    def boom(request):
        raise httpx.ConnectError("no route to host")

    p = provider(cfg, boom)
    with pytest.raises(AIUnavailable, match="unreachable"):
        await p.parse("hi", BroadcastDraft, site="broadcast")
    await p.aclose()


async def test_a_tool_that_raises_is_reported_to_the_model_not_to_the_operator(cfg):
    """A failing tool is an answer the model can recover from — "that did not
    work, here is why" — not the end of the turn."""

    class Broken(Ctx):
        async def zone_state(self, zone_id):
            raise RuntimeError("store unavailable")

    handler = replies(
        sse(delta(tool_calls=[{"index": 0, "id": "t", "type": "function",
                               "function": {"name": "get_zone_state", "arguments": '{"zone_id":"Z05"}'}}]),
            delta(finish="tool_calls")),
        sse(delta("I could not read that zone."), delta(finish="stop")),
    )
    p = provider(cfg, handler)
    events = [e async for e in p.stream_turn([{"role": "user", "content": "?"}], build_tools(Broken()))]
    await p.aclose()

    result = json.loads(next(e for e in events if e.kind == "tool_result").outcome.result)
    assert "store unavailable" in result["error"]
    assert events[-1].kind == "done", "a broken tool must not abort the turn"


async def test_malformed_tool_arguments_are_reported_to_the_model(cfg):
    handler = replies(
        sse(delta(tool_calls=[{"index": 0, "id": "t", "type": "function",
                               "function": {"name": "get_zone_state", "arguments": "{not json"}}]),
            delta(finish="tool_calls")),
        sse(delta("retrying"), delta(finish="stop")),
    )
    p = provider(cfg, handler)
    events = [e async for e in p.stream_turn([{"role": "user", "content": "?"}], build_tools(Ctx()))]
    await p.aclose()
    assert "not valid JSON" in json.loads(next(e for e in events if e.kind == "tool_result").outcome.result)["error"]


async def test_a_call_to_a_tool_that_does_not_exist_is_reported_not_raised(cfg):
    handler = replies(
        sse(delta(tool_calls=[{"index": 0, "id": "t", "type": "function",
                               "function": {"name": "delete_everything", "arguments": "{}"}}]),
            delta(finish="tool_calls")),
        sse(delta("no such tool"), delta(finish="stop")),
    )
    p = provider(cfg, handler)
    events = [e async for e in p.stream_turn([{"role": "user", "content": "?"}], build_tools(Ctx()))]
    await p.aclose()
    assert "unknown tool" in json.loads(next(e for e in events if e.kind == "tool_result").outcome.result)["error"]


# ---------------------------------------------------------------------------
# 7. Proposals remain unsent until human approval — under *this* provider
# ---------------------------------------------------------------------------


async def test_the_proposal_gate_survives_the_provider_swap(cfg):
    """The gate lives in `app/ai/tools.py`, which neither provider touches —
    so this asserts the property through the OpenRouter loop rather than
    trusting that it transferred."""
    handler = replies(
        sse(
            delta(tool_calls=[
                {"index": 0, "id": "b", "type": "function",
                 "function": {"name": "draft_broadcast",
                              "arguments": '{"zone_id":"Z05","intent":"move to the Assembly Ground gate","languages":[]}'}},
                {"index": 1, "id": "m", "type": "function",
                 "function": {"name": "dispatch_marshals", "arguments": '{"zone_id":"Z05","count":8}'}},
            ]),
            delta(finish="tool_calls"),
        ),
        sse(delta("I have proposed two actions for your approval."), delta(finish="stop")),
    )
    ctx = Ctx()
    p = provider(cfg, handler)
    events = [e async for e in p.stream_turn([{"role": "user", "content": "help"}], build_tools(ctx))]
    await p.aclose()

    results = [json.loads(e.outcome.result) for e in events if e.kind == "tool_result"]
    assert results[0]["proposed"] is True and results[0]["sent"] is False
    assert results[1]["proposed"] is True and results[1]["dispatched"] is False
    # And the proposals exist only as descriptions of a request nobody made.
    assert [p.kind for p in ctx.proposals] == ["broadcast", "marshals"]
    assert ctx.proposals[0].endpoint == "/v1/broadcast/draft"
    assert ctx.proposals[1].endpoint == "/v1/tasks"


async def test_a_model_cannot_reach_an_execution_path_by_naming_one(cfg):
    """There is no tool that applies an intervention, sends a broadcast, or
    moves the simulator. Asking for one gets an error, not an effect."""
    ctx = Ctx()
    names = {spec.name for spec in build_tools(ctx)}
    for forbidden in ("apply_intervention", "send_broadcast", "sim_control", "set_zone_state", "approve"):
        assert forbidden not in names

    handler = replies(
        sse(delta(tool_calls=[{"index": 0, "id": "x", "type": "function",
                               "function": {"name": "apply_intervention",
                                            "arguments": '{"zone_id":"Z05"}'}}]),
            delta(finish="tool_calls")),
        sse(delta("I cannot do that."), delta(finish="stop")),
    )
    p = provider(cfg, handler)
    events = [e async for e in p.stream_turn([{"role": "user", "content": "just do it"}], build_tools(ctx))]
    await p.aclose()
    assert "unknown tool" in json.loads(next(e for e in events if e.kind == "tool_result").outcome.result)["error"]
    assert ctx.proposals == []


# ---------------------------------------------------------------------------
# 8. An AI failure cannot affect the deterministic safety system
# ---------------------------------------------------------------------------


def test_the_risk_and_intervention_engines_do_not_import_the_ai_layer():
    """The strongest form of the guarantee: it is a property of the dependency
    graph, not of anyone remembering to be careful. If this ever fails, an AI
    outage has become able to reach the safety path."""
    import ast
    from pathlib import Path

    root = Path(__file__).resolve().parents[1] / "app"
    for name in ("risk.py", "interventions.py", "alerting.py", "fusion.py", "store.py",
                 "twin.py", "routing.py", "sim/engine.py", "sim/propagate.py"):
        tree = ast.parse((root / name).read_text())
        imported = {
            node.module or ""
            for node in ast.walk(tree)
            if isinstance(node, ast.ImportFrom)
        } | {
            alias.name
            for node in ast.walk(tree)
            if isinstance(node, ast.Import)
            for alias in node.names
        }
        offenders = [m for m in imported if m.startswith("app.ai") or m == "anthropic" or m == "openai"]
        assert not offenders, f"{name} imports {offenders} — the safety path must not depend on a model"


def test_a_simulation_tick_makes_no_model_call():
    """PRD's tick budget is 500 ms and the risk engine runs every 2 s of
    scenario time. An LLM call anywhere on that path would be both a latency
    disaster and a correctness one — the tick must produce the same numbers
    whether or not a provider is reachable."""
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    calls: list[str] = []

    class Exploding:
        available = True
        unavailable_reason = None

        def require(self):
            calls.append("require")

        async def stream_turn(self, *a, **k):
            calls.append("stream_turn")
            raise AssertionError("the tick path must never call a model")
            yield  # pragma: no cover

        async def parse(self, *a, **k):
            calls.append("parse")
            raise AssertionError("the tick path must never call a model")

        async def stream_text(self, *a, **k):
            calls.append("stream_text")
            raise AssertionError("the tick path must never call a model")
            yield  # pragma: no cover

    # The pipeline has no AI handle at all — which is the point — so this
    # asserts the shape of the dependency as well as the behaviour.
    assert not hasattr(pipeline, "ai")
    for _ in range(200):
        pipeline.process_tick(engine.step())
    assert calls == []
    assert pipeline.store.latest["Z05"].crs >= 0


def test_the_scored_scenario_is_identical_with_and_without_a_provider(monkeypatch):
    """The deterministic guarantee, measured: the same replay produces the
    same risk numbers whether a provider is configured, misconfigured, or
    exploding."""
    def run():
        engine, pipeline = build_pipeline(SCENARIO_PATH)
        for _ in range(400):
            pipeline.process_tick(engine.step())
        return [(z.zone_id, round(z.crs, 6), z.level) for z in pipeline.store.latest.values()]

    monkeypatch.delenv("AI_PROVIDER", raising=False)
    baseline = run()
    monkeypatch.setenv("AI_PROVIDER", "openrouter")
    monkeypatch.setenv("OPENROUTER_API_KEY", "sk-or-broken")
    monkeypatch.setenv("OPENROUTER_MODEL", "does/not-exist")
    assert run() == baseline


async def test_an_ai_failure_leaves_incident_reporting_working(cfg):
    """The one AI call on a citizen-facing path. A provider outage must
    degrade it to the heuristic, not lose the report."""
    from app.ai.reports import normalise
    from app.schemas import IncidentCreate

    p = provider(cfg, lambda r: httpx.Response(500, json={"error": {"message": "down"}}))
    body = IncidentCreate(zone_id="Z05", category="crowd_surge", raw_text="very tight")
    result = await normalise(AIClient(cfg.ai, system="brief", provider=p), body, "East Corridor")
    await p.aclose()

    assert result.source == "heuristic"
    assert result.dedup_key == "crowd_surge-east-corridor"


# ---------------------------------------------------------------------------
# The tool contract did not change
# ---------------------------------------------------------------------------


def test_the_explicit_schemas_match_what_the_anthropic_sdk_derives():
    """`ToolSpec.parameters` is written out by hand so the contract is
    readable in one place; the Anthropic provider still hands the SDK the
    underlying function, which derives its own schema from the signature. If
    those two ever disagree, one provider is being told something different
    from the other — so they are pinned together here."""
    anthropic = pytest.importorskip("anthropic")

    for spec in build_tools(Ctx()):
        derived = anthropic.beta_async_tool(spec.handler).to_dict()["input_schema"]
        assert spec.name == derived["name"] if "name" in derived else True
        assert set(spec.parameters["properties"]) == set(derived["properties"]), spec.name
        assert set(spec.parameters["required"]) == set(derived.get("required", [])), spec.name
        for field, schema in spec.parameters["properties"].items():
            assert schema["type"] == derived["properties"][field]["type"], f"{spec.name}.{field}"


def test_both_providers_render_the_same_tool_into_their_own_shape(cfg):
    spec = build_tools(Ctx())[0]
    anthropic_shape = spec.anthropic()
    openai_shape = spec.openai()

    assert anthropic_shape["name"] == openai_shape["function"]["name"] == "get_zone_state"
    assert anthropic_shape["input_schema"] == openai_shape["function"]["parameters"]
    assert openai_shape["type"] == "function"


def test_a_toolspec_is_the_neutral_contract():
    """No vendor type is reachable from the tool definitions — which is what
    lets a provider be swapped by an environment variable."""
    for spec in build_tools(Ctx()):
        assert isinstance(spec, ToolSpec)
        assert type(spec.parameters) is dict


def test_anthropic_remains_selectable_and_unchanged(cfg):
    p = AnthropicProvider(cfg.ai, system="brief", api_key="sk-test")
    assert p.key == "anthropic" and p.model == cfg.ai.model
    assert p.available
    assert p._common("copilot")["output_config"]["effort"] == cfg.ai.effort.copilot
