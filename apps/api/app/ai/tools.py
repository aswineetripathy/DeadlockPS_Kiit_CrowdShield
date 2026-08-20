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
"""

from __future__ import annotations

import json
from typing import Any, Protocol

from anthropic import beta_async_tool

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

    @beta_async_tool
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

    @beta_async_tool
    async def get_venue_summary() -> str:
        """Every zone ranked by Crush Risk Score, with level, density,
        time-to-critical and reporting lanes, plus open alerts, total occupancy
        and the scenario clock. Start here when the operator asks an open
        question about the venue rather than about a named zone.
        """
        return _dump(await ctx.venue_summary())

    @beta_async_tool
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

    @beta_async_tool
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

    @beta_async_tool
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

    @beta_async_tool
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

    return [
        get_zone_state,
        get_venue_summary,
        query_history,
        run_counterfactual,
        draft_broadcast,
        dispatch_marshals,
    ]


#: Tools that would change the world if they were allowed to. Nothing in this
#: module lets them; the list exists so the dashboard can badge a proposal
#: differently from a lookup, and so a test can assert the split is real.
PROPOSAL_TOOLS = frozenset({"draft_broadcast", "dispatch_marshals"})
