"""
The Command Copilot (PRD §8.1) — one operator turn, streamed.

Not a chatbot bolted onto a dashboard. The copilot has real tools and reads
the same live state the operator is looking at; what it cannot do is act. Six
tools, four of which read and two of which return proposals (see
`app/ai/tools.py`), and a system prompt that forbids stating any metric it has
not fetched.

The visible tool-call trace matters as much as the answer. PRD §13 lists
"the copilot inventing numbers" as risk R6, and the mitigation is not only the
prompt rule — it is that every `get_zone_state` and `run_counterfactual` shows
up on screen as it happens, so an audience can watch the model read real state
instead of taking its word for it. That is why this module normalises the
SDK's stream into `TurnEvent`s including the tool calls, rather than yielding
text alone.

**History is client-owned and untrusted.** The Messages API is stateless, so
the dashboard sends the thread back each turn. It is sanitised here before it
reaches a prompt: two roles, string content, bounded length. A control-room
browser is not a threat model to lose sleep over, but a conversation log is
still the wrong thing to pass through unchecked.
"""

from __future__ import annotations

import json
import logging
from collections.abc import AsyncIterator
from typing import Any, Optional

from app.ai.client import AIClient, AIUnavailable, TurnEvent
from app.ai.tools import CopilotContext, build_tools
from app.schemas import CopilotMessage, CopilotProposal

logger = logging.getLogger("crowdshield.ai")

MAX_HISTORY_TURNS = 20
MAX_TURN_CHARS = 8000


class ProposalStore:
    """Proposals the copilot has put in front of an operator this run.

    Kept so an Approve click can quote a proposal id rather than post a body
    the client assembled, and so the ledger's "proposed" and "approved"
    entries refer to the same object. Cleared on a simulator reset, like every
    other rehearsal-scoped record.
    """

    def __init__(self) -> None:
        self._by_id: dict[str, CopilotProposal] = {}

    def reset(self) -> None:
        self._by_id.clear()

    def add(self, proposal: CopilotProposal) -> CopilotProposal:
        self._by_id[proposal.id] = proposal
        return proposal

    def get(self, proposal_id: str) -> Optional[CopilotProposal]:
        return self._by_id.get(proposal_id)

    def list(self) -> list[CopilotProposal]:
        return sorted(self._by_id.values(), key=lambda p: p.created_at, reverse=True)


def sanitise_history(history: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Keep the last few well-formed turns and drop everything else."""
    clean: list[dict[str, Any]] = []
    for turn in history[-MAX_HISTORY_TURNS:]:
        role = turn.get("role")
        content = turn.get("content")
        if role in ("user", "assistant") and isinstance(content, str) and content.strip():
            clean.append({"role": role, "content": content[:MAX_TURN_CHARS]})
    # The API requires the thread to start with a user turn.
    while clean and clean[0]["role"] != "user":
        clean.pop(0)
    return clean


class Copilot:
    def __init__(self, ai: AIClient, proposals: ProposalStore):
        self.ai = ai
        self.proposals = proposals

    async def stream(
        self,
        body: CopilotMessage,
        ctx: CopilotContext,
        situation: str = "",
    ) -> AsyncIterator[TurnEvent]:
        """Run one turn, yielding normalised events.

        `situation` is the volatile part of the prompt — which zone the
        operator has open, what the scenario clock reads. It is passed as a
        separate system block *after* the cached venue brief so it cannot
        invalidate the cache; see `AIClient._system_blocks`.
        """
        messages = sanitise_history(body.history) + [{"role": "user", "content": body.message[:MAX_TURN_CHARS]}]
        tools = build_tools(ctx)
        try:
            async for event in self.ai.stream_turn(messages, tools, instruction=situation or None):
                yield event
        except AIUnavailable as exc:
            yield TurnEvent(kind="error", text=str(exc))
        except Exception as exc:  # noqa: BLE001 - a copilot failure must not take the tick loop with it
            logger.exception("copilot turn failed")
            yield TurnEvent(kind="error", text=f"Copilot failed: {exc}")


# ---------------------------------------------------------------------------
# SSE encoding (PRD §11.3 — "Copilot turn (SSE stream)")
# ---------------------------------------------------------------------------


def sse(event: TurnEvent, proposals: ProposalStore) -> str:
    """One `TurnEvent` as a Server-Sent Event frame.

    A proposal is emitted as its own event type rather than buried in the tool
    result, because the dashboard renders it as a card with an Approve button
    and should not have to parse tool output to find one.
    """
    name = event.kind
    payload: dict[str, Any]
    if event.kind == "text" or event.kind == "thinking":
        payload = {"delta": event.text}
    elif event.kind == "tool_use" and event.tool is not None:
        payload = {"id": event.tool.id, "name": event.tool.name, "input": event.tool.input}
    elif event.kind == "tool_result" and event.outcome is not None:
        payload = {"id": event.outcome.id, "name": event.outcome.name, "result": _summarise(event.outcome.result)}
        proposal = _proposal_in(event.outcome.result, proposals)
        if proposal is not None:
            return _frame("tool_result", payload) + _frame("proposal", proposal.model_dump(mode="json"))
    elif event.kind == "done":
        payload = {"usage": event.usage or {}}
    else:
        payload = {"message": event.text}
    return _frame(name, payload)


def _frame(name: str, payload: dict[str, Any]) -> str:
    return f"event: {name}\ndata: {json.dumps(payload, default=str)}\n\n"


def _summarise(result: Any) -> str:
    """Tool results reach the wire as a short string. The dashboard shows the
    trace so an operator can see *that* a tool ran and what it was asked; the
    full payload is already in the model's context and would be a wall of JSON
    on a control-room screen."""
    text = result if isinstance(result, str) else json.dumps(result, default=str, sort_keys=True)
    if isinstance(result, list):  # SDK tool_result content blocks
        parts = [b.get("text", "") if isinstance(b, dict) else str(b) for b in result]
        text = "".join(parts)
    return text if len(text) <= 400 else text[:397] + "…"


def _proposal_in(result: Any, proposals: ProposalStore) -> Optional[CopilotProposal]:
    """Find a proposal id inside a tool result, if the tool made one."""
    text = _summarise(result)
    try:
        data = json.loads(text)
    except (ValueError, TypeError):
        return None
    if not isinstance(data, dict):
        return None
    proposal_id = data.get("proposal_id")
    return proposals.get(proposal_id) if isinstance(proposal_id, str) else None
