"""
The copilot's tools (PRD §8.1).

Six tools, and one rule that separates them into two kinds.

**Read tools** — `get_zone_state`, `get_venue_summary`, `query_history`,
`run_counterfactual` — return live numbers. They are how the copilot is
allowed to know anything: the system prompt forbids stating a metric it has
not fetched, so this is the entire surface through which reality reaches it.
`run_counterfactual` is a read tool despite sounding like an action — it runs
on a private copy of the twin and changes nothing.

**Proposal tools** — `draft_broadcast`, `dispatch_marshals` — look like they
act and do not. They return a `CopilotProposal`: a described action carrying
the exact HTTP request an operator's Approve click will send. The API is
stateless and cannot open a gate; only a person can. PRD §8.1 asks for the
approval gate to live in the tool runner's per-turn hooks — putting it *inside
the tool* is stronger, because there is then no code path in which the effect
exists to be intercepted, and no hook to forget to register.

Tools are built as closures over a `CopilotContext` rather than as module
functions over a global. That keeps this module free of any dependency on the
running server (`app/main.py` supplies the context, with its own locking) and
makes the whole set trivially fakeable in tests.

**Nothing here is vendor-specific.** Each tool is a `ToolSpec` — a name, a
description, plain JSON Schema, and an async handler — which
`app/ai/provider.py` renders into Anthropic's or OpenAI's wire shape. The
schemas are written out rather than derived from the signatures because the
tool surface handed to a model is a contract, and a contract belongs in one
readable place; `tests/test_ai_layer.py` pins each one against the schema the
Anthropic SDK derives from the same function, so they cannot drift.
"""

from __future__ import annotations

import inspect
import json
from typing import Any, Protocol

from app.ai.provider import ToolSpec
from app.schemas import CopilotProposal


class CopilotContext(Protocol):
    """What the tools need from the running system.

    Every method is async because the implementations serialise against the
    simulator's tick loop — reading crowd state mid-tick, or running a
    counterfactual seeded from a half-advanced venue, would give the copilot
    a picture no operator is looking at.
    """

    async def zone_state(self, zone_id: str) -> dict[str, Any]: ...

    async def venue_summary(self) -> dict[str, Any]: ...

    async def zone_history(self, zone_id: str, window: str) -> dict[str, Any]: ...

    async def counterfactual(self, zone_id: str, actions: list[dict[str, Any]]) -> dict[str, Any]: ...

    async def propose_broadcast(self, zone_id: str, intent: str, languages: list[str]) -> CopilotProposal: ...

    async def propose_marshals(self, zone_id: str, count: int) -> CopilotProposal: ...


def _dump(value: Any) -> str:
    """Tool results go back as text. Sorted keys so a repeated call renders
    identically — the tool-result blocks are part of the cached prefix on the
    next turn, and unsorted `json.dumps` is a classic silent cache invalidator."""
    return json.dumps(value, sort_keys=True, default=str)


def build_tools(ctx: CopilotContext) -> list[Any]:
    """The six tools, bound to a live context.

    Order is fixed. Tools render before the system prompt in the cached
    prefix, so a set that reordered between calls would invalidate the venue
    brief's cache on every request.
    """

    async def get_zone_state(zone_id: str) -> str:
        """Current fused state of one zone: density, crowd pressure, divergence,
        counterflow, occupancy, Crush Risk Score, risk level, time-to-critical,
        the per-driver decomposition of the score, which sensing lanes are
        reporting, and the fused confidence. This is the only way to learn what
        is happening in a zone right now.

        Args:
            zone_id: Zone id such as Z05. Use get_venue_summary if unsure.
        """
        return _dump(await ctx.zone_state(zone_id))

    async def get_venue_summary() -> str:
        """Every zone ranked by Crush Risk Score, with level, density,
        time-to-critical and reporting lanes, plus open alerts, total occupancy
        and the scenario clock. Start here when the operator asks an open
        question about the venue rather than about a named zone.
        """
        return _dump(await ctx.venue_summary())

    async def query_history(zone_id: str, window: str = "10m") -> str:
        """Time series for one zone over a recent window — what happened, not
        what is happening. Answers questions like "was it already climbing at
        18:40?". Returns samples of Crush Risk Score, density, crowd pressure
        and occupancy, plus the window's peak and the direction of travel.

        Args:
            zone_id: Zone id such as Z05.
            window: Lookback in simulated time, like 90s, 10m or 2h. Defaults to 10m.
        """
        return _dump(await ctx.zone_history(zone_id, window))

    async def run_counterfactual(zone_id: str, actions: list[dict[str, Any]]) -> str:
        """Predict what a set of actions would do, against doing nothing.

        Runs the actions on a private copy of the venue through the same flow
        model and risk model that raised the alert, over a 15-minute horizon,
        and returns both projections plus the deltas: venue-wide peak crowd
        pressure, the zone's peak Crush Risk Score, lead time gained, and the
        change in how many people are in an Orange-or-worse zone. Changes
        nothing — this is a simulation, not an instruction.

        Args:
            zone_id: The zone the question is about, such as Z05.
            actions: Action objects. Each is {"type": ACTION_TYPE, "target": ID,
                "params": {...}}. Types: OPEN_GATE, CLOSE_GATE, METER_GATE
                (params.rate_pps), ONE_WAY (params.direction "fwd" or "rev"),
                OPEN_EMERGENCY_EXIT, DIVERT, DEPLOY_MARSHALS (params.marshals),
                BROADCAST. Target is a gate id for the gate actions, a passage id
                like "Z04->Z05" for ONE_WAY and DIVERT, and a zone id otherwise.
        """
        return _dump(await ctx.counterfactual(zone_id, actions))

    async def draft_broadcast(zone_id: str, intent: str, languages: list[str]) -> str:
        """Compose a multilingual announcement for the people in a zone and
        return it as a **proposal**. Nothing is sent. The draft appears on the
        operator's screen with an Approve button; only they can send it.

        Say what you want the crowd to do, not what is wrong — "move toward the
        Assembly Ground exit" rather than "the corridor is dangerous".

        Args:
            zone_id: Zone whose visitors should receive it, such as Z05.
            intent: What the crowd should do, in one plain sentence.
            languages: ISO codes to generate. Pass an empty list for all eight
                configured languages, which is almost always right.
        """
        proposal = await ctx.propose_broadcast(zone_id, intent, languages)
        return _dump(
            {
                "proposed": True,
                "sent": False,
                "proposal_id": proposal.id,
                "summary": proposal.summary,
                "note": "Drafted and shown to the operator. It is not sent until they approve it.",
            }
        )

    async def dispatch_marshals(zone_id: str, count: int) -> str:
        """Stage a marshal deployment to a zone and return it as a **proposal**.
        No marshal is dispatched. The task appears on the operator's screen with
        an Approve button; only they can issue it.

        Args:
            zone_id: Zone the marshals would go to, such as Z05.
            count: How many marshals.
        """
        proposal = await ctx.propose_marshals(zone_id, count)
        return _dump(
            {
                "proposed": True,
                "dispatched": False,
                "proposal_id": proposal.id,
                "summary": proposal.summary,
                "note": "Staged and shown to the operator. Nobody is dispatched until they approve it.",
            }
        )

    zone_arg = {"type": "string", "description": "Zone id such as Z05."}
    return [
        ToolSpec(
            name="get_zone_state",
            description=_describe(get_zone_state),
            parameters=_object({"zone_id": {**zone_arg, "description": "Zone id such as Z05. Use get_venue_summary if unsure."}}),
            handler=get_zone_state,
        ),
        ToolSpec(
            name="get_venue_summary",
            description=_describe(get_venue_summary),
            parameters=_object({}),
            handler=get_venue_summary,
        ),
        ToolSpec(
            name="query_history",
            description=_describe(query_history),
            parameters=_object(
                {
                    "zone_id": zone_arg,
                    "window": {
                        "type": "string",
                        "description": "Lookback in simulated time, like 90s, 10m or 2h. Defaults to 10m.",
                    },
                },
                required=["zone_id"],
            ),
            handler=query_history,
        ),
        ToolSpec(
            name="run_counterfactual",
            description=_describe(run_counterfactual),
            parameters=_object(
                {
                    "zone_id": {"type": "string", "description": "The zone the question is about, such as Z05."},
                    "actions": {
                        "type": "array",
                        "description": ACTIONS_DESCRIPTION,
                        "items": {"type": "object", "additionalProperties": True},
                    },
                }
            ),
            handler=run_counterfactual,
        ),
        ToolSpec(
            name="draft_broadcast",
            description=_describe(draft_broadcast),
            parameters=_object(
                {
                    "zone_id": {"type": "string", "description": "Zone whose visitors should receive it, such as Z05."},
                    "intent": {"type": "string", "description": "What the crowd should do, in one plain sentence."},
                    "languages": {
                        "type": "array",
                        "items": {"type": "string"},
                        "description": "ISO codes to generate. Pass an empty list for all eight configured languages, which is almost always right.",
                    },
                }
            ),
            handler=draft_broadcast,
        ),
        ToolSpec(
            name="dispatch_marshals",
            description=_describe(dispatch_marshals),
            parameters=_object(
                {
                    "zone_id": {"type": "string", "description": "Zone the marshals would go to, such as Z05."},
                    "count": {"type": "integer", "description": "How many marshals."},
                }
            ),
            handler=dispatch_marshals,
        ),
    ]




#: Spelled out once and shared by the schema and the docstring, because the
#: action vocabulary is the one part of the tool surface a model most often
#: gets subtly wrong and the two must say exactly the same thing.
ACTIONS_DESCRIPTION = (
    'Action objects. Each is {"type": ACTION_TYPE, "target": ID, "params": {...}}. '
    "Types: OPEN_GATE, CLOSE_GATE, METER_GATE (params.rate_pps), ONE_WAY "
    '(params.direction "fwd" or "rev"), OPEN_EMERGENCY_EXIT, DIVERT, '
    "DEPLOY_MARSHALS (params.marshals), BROADCAST. Target is a gate id for the "
    'gate actions, a passage id like "Z04->Z05" for ONE_WAY and DIVERT, and a '
    "zone id otherwise."
)


def _object(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    """A strict object schema. Both providers' strict modes want
    `additionalProperties: false` and an explicit `required` list."""
    return {
        "type": "object",
        "properties": properties,
        "required": required if required is not None else list(properties),
        "additionalProperties": False,
    }


def _describe(func: Any) -> str:
    """The handler's docstring, minus its `Args:` block.

    Per-argument text lives in the schema, so repeating it in the description
    would send the model the same words twice and make the two drift.
    """
    doc = inspect.cleandoc(func.__doc__ or "")
    return doc.split("\n\nArgs:", 1)[0].split("\nArgs:", 1)[0].strip()


#: Tools that would change the world if they were allowed to. Nothing in this
#: module lets them; the list exists so the dashboard can badge a proposal
#: differently from a lookup, and so a test can assert the split is real.
PROPOSAL_TOOLS = frozenset({"draft_broadcast", "dispatch_marshals"})
