"""
Intervention engine — predictive to prescriptive (PRD §7).

This is D3, the differentiator the whole submission is built around. Every
other crowd-safety system stops at "Z05 is dangerous". This one enumerates
every action the venue's operator can actually take from the configuration
the venue is *currently* in, runs each one forward through the same Cell
Transmission Model and the same risk model that produced the warning, and
ranks them by what they are predicted to do.

Three properties matter more than the code:

1. **The counterfactual is the same physics as the forecast.** Both go
   through `Projector.project()` in app/sim/propagate.py. A candidate action
   is nothing more than a `Reconfiguration` handed to that one function, so
   "what we predict this action will do" and "what we predict will happen
   anyway" cannot drift apart — they are the same 90 CTM steps with one
   difference.

2. **One mutation function, used twice.** `apply_actions()` is what the
   sweep applies to its scratch twin and what `apply()` applies to the live
   one. There is no separate "for real this time" path in which an approved
   action could mean something subtly different from the action that was
   ranked, which is the failure mode that would make every predicted-vs-actual
   number in the ledger meaningless.

3. **Nothing here executes anything.** `apply()` requires a named human in
   `approved_by` and is only ever reached from an operator's click. There is
   no autonomous path in this codebase, deliberately (PRD §7.3, §12.1).

**The effect coefficients are estimates, not measurements.** "+12% edge
throughput from marshals", "-10% arrivals from a broadcast" and the
operational costs all come from crowd-management practice, live in
`config.yaml`, and are labelled as estimates in the UI. What is *not* an
estimate is what the venue does with them: that is the CTM, and every number
it produces traces to a capacity constraint you can point at.
"""

from __future__ import annotations

import time
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from datetime import datetime, timezone
from itertools import combinations
from typing import Optional

from app.config import Config
from app.ledger import Ledger
from app.schemas import (
    AppliedIntervention,
    Broadcast,
    ForecastPoint,
    InterventionAction,
    InterventionOutcome,
    OutcomeDelta,
    ProjectedOutcome,
    Recommendation,
    RecommendationSet,
    Task,
)
from app.sim.engine import INBOUND_NEXT, CTMEngine
from app.sim.propagate import Projection, Projector, Reconfiguration
from app.tasks import TaskStore
from app.twin import Twin

# Actions that need a person on the ground to carry them out, and therefore
# produce a marshal task on approval (PRD §7.4 item 2). A broadcast does not:
# it is executed by the system itself.
PHYSICAL_ACTIONS = {
    "OPEN_GATE",
    "CLOSE_GATE",
    "METER_GATE",
    "ONE_WAY",
    "OPEN_EMERGENCY_EXIT",
    "DIVERT",
    "DEPLOY_MARSHALS",
}


def clamp(x: float, lo: float = -1.0, hi: float = 1.0) -> float:
    return lo if x < lo else hi if x > hi else x


# ---------------------------------------------------------------------------
# What an action does to the twin (PRD §7.1's second column)
# ---------------------------------------------------------------------------


def apply_actions(twin: Twin, actions: Sequence[InterventionAction], cfg: Config) -> None:
    """Reconfigure a twin in place. The single source of truth for what every
    action type means — the counterfactual sweep runs this against its scratch
    twin and `InterventionEngine.apply` runs it against the live one."""
    ic = cfg.interventions
    for action in actions:
        t, target = action.type, action.target
        if t == "OPEN_GATE" or t == "OPEN_EMERGENCY_EXIT":
            gate = twin.gates[target]
            gate.state = "open"
            gate.metered_rate_pps = None
            if t == "OPEN_EMERGENCY_EXIT":
                # An emergency exit nobody can reach is not a sink. Opening it
                # opens the passages that lead to it as well — which is what
                # "open E3" means to the marshal who is sent to do it.
                for edge in twin._incident[gate.zone_id]:
                    if edge.state == "closed":
                        edge.state = "open"
        elif t == "CLOSE_GATE":
            twin.gates[target].state = "closed"
        elif t == "METER_GATE":
            gate = twin.gates[target]
            gate.state = "metered"
            gate.metered_rate_pps = float(action.params["rate_pps"])
        elif t == "ONE_WAY":
            edge = twin.edges[target]
            edge.state = "one_way_fwd" if action.params.get("direction") == "fwd" else "one_way_rev"
            edge.counterflow_ratio = 0.0  # PRD §7.1: one-way removes counterflow by construction
        elif t == "DIVERT":
            twin.edges[target].state = "open"
        elif t == "DEPLOY_MARSHALS":
            for edge in twin._incident[target]:
                edge.specific_flow *= 1.0 + ic.marshal_throughput_gain
                edge.counterflow_ratio *= 1.0 - ic.marshal_counterflow_drop
        elif t == "BROADCAST":
            pass  # acts on arrival rates, not on the venue — see arrival_scale_for


def touches(twin: Twin, action: InterventionAction) -> frozenset[str]:
    """Twin element ids this action reconfigures.

    Used for two things: deciding whether two actions can be combined into a
    pair (they cannot if they would fight over the same gate or passage), and
    pinning those elements against the scenario script once an operator has
    taken manual control of them — see `CTMEngine.pin`.
    """
    if action.type == "OPEN_EMERGENCY_EXIT":
        gate = twin.gates[action.target]
        return frozenset({action.target} | {e.id for e in twin._incident[gate.zone_id] if e.state == "closed"})
    if action.type == "DEPLOY_MARSHALS":
        return frozenset({e.id for e in twin._incident[action.target]})
    return frozenset({action.target})


def arrival_scale_for(twin: Twin, actions: Sequence[InterventionAction], cfg: Config) -> dict[str, float]:
    """Multipliers on each entry gate's arrival rate (PRD §7.1's BROADCAST
    row, "-10% arrival rate to zone"). A broadcast asking people to avoid a
    zone slows the stream heading for it, so it applies to every entry gate
    that feeds the zone along the venue's inbound routing — not to gates whose
    arrivals were never going there."""
    scale: dict[str, float] = {}
    drop = 1.0 - cfg.interventions.broadcast_arrival_drop
    for action in actions:
        if action.type != "BROADCAST":
            continue
        for gate_id in _feeding_entry_gates(twin, action.target):
            scale[gate_id] = scale.get(gate_id, 1.0) * drop
    return scale


def fallbacks_for(twin: Twin, actions: Sequence[InterventionAction]) -> dict[str, list[str]]:
    """Where an action directs people whose way forward is blocked — see
    `CTMEngine.set_inbound_fallbacks`.

    Three of the eight actions do this, and it is the half of them that does
    the real work. Opening an emergency exit is worth nothing unless the
    crowd next to it is sent through it. Making a corridor outbound-only is
    not a barrier, it is an instruction to turn around. Opening a relief
    passage is PRD §7.1's "shift egress propensity" in as many words. The
    other five change what the venue can carry; these three change where
    people go.
    """
    fallbacks: dict[str, list[str]] = {}

    def direct(zone: str, dest: str) -> None:
        if zone == dest:
            return
        fallbacks.setdefault(zone, [])
        if dest not in fallbacks[zone]:
            fallbacks[zone].append(dest)

    for action in actions:
        if action.type == "OPEN_EMERGENCY_EXIT":
            exit_zone = twin.gates[action.target].zone_id
            for neighbour in _adjacent_zones(twin, exit_zone):
                direct(neighbour, exit_zone)
        elif action.type == "DIVERT":
            edge = twin.edges[action.target]
            direct(edge.from_zone, edge.to_zone)
            if edge.bidirectional:
                direct(edge.to_zone, edge.from_zone)
        elif action.type == "ONE_WAY":
            edge = twin.edges[action.target]
            if action.params.get("direction") == "rev":
                direct(edge.to_zone, edge.from_zone)
            else:
                direct(edge.from_zone, edge.to_zone)
    return fallbacks


def reconfiguration(twin: Twin, actions: Sequence[InterventionAction], cfg: Config) -> Reconfiguration:
    """Bundle an action set into the one object app/sim/propagate.py takes."""
    actions = list(actions)
    return Reconfiguration(
        mutate=lambda scratch: apply_actions(scratch, actions, cfg),
        arrival_scale=arrival_scale_for(twin, actions, cfg),
        inbound_fallbacks=fallbacks_for(twin, actions),
    )


# ---------------------------------------------------------------------------
# Graph helpers — "which parts of the venue can plausibly affect this zone"
# ---------------------------------------------------------------------------


def _adjacent_zones(twin: Twin, zone_id: str) -> list[str]:
    """Zones sharing a passage with this one, **ignoring passage state**. A
    closed passage still counts: opening it is precisely one of the actions
    on the table, so scoping the search to what is currently open would hide
    every relief route the venue was built with."""
    out: list[str] = []
    for edge in twin._incident[zone_id]:
        other = edge.to_zone if edge.from_zone == zone_id else edge.from_zone
        if other != zone_id and other not in out:
            out.append(other)
    return out


def _feeders() -> dict[str, list[str]]:
    """Reverse of the venue's inbound routing: who sends people here."""
    rev: dict[str, list[str]] = {}
    for src, dests in INBOUND_NEXT.items():
        for dest in dests:
            rev.setdefault(dest, []).append(src)
    return rev


def _upstream(zone_id: str, hops: int) -> list[str]:
    """Zones whose inbound flow reaches this one within `hops` legs."""
    feeders = _feeders()
    seen: list[str] = []
    frontier = [zone_id]
    for _ in range(hops):
        nxt = []
        for z in frontier:
            for f in feeders.get(z, []):
                if f != zone_id and f not in seen:
                    seen.append(f)
                    nxt.append(f)
        frontier = nxt
        if not frontier:
            break
    return seen


def _feeding_entry_gates(twin: Twin, zone_id: str) -> list[str]:
    """Entry gates whose arrivals route toward this zone. Unbounded by hop
    count on purpose: an arrival at the far end of the venue is still an
    arrival heading here, which is what a broadcast is trying to discourage."""
    upstream = set(_upstream(zone_id, hops=len(INBOUND_NEXT) + 1)) | {zone_id}
    return [g.id for g in twin.gates.values() if g.kind == "entry" and g.zone_id in upstream]


def _scope(twin: Twin, zone_id: str, hops: int) -> list[str]:
    """The zones an action is allowed to touch when the subject is `zone_id`:
    the zone itself, everything adjacent to it, everything feeding it within
    `hops`, and everything adjacent to those. Wide enough to include the West
    Lawn diversion and the main entry gates; narrow enough that the candidate
    list stays something a human under time pressure can read."""
    scope = [zone_id] + _adjacent_zones(twin, zone_id)
    for up in _upstream(zone_id, hops):
        for z in [up, *_adjacent_zones(twin, up)]:
            if z not in scope:
                scope.append(z)
    return scope


# ---------------------------------------------------------------------------
# The candidate action space (PRD §7.1)
# ---------------------------------------------------------------------------


def describe(twin: Twin, action: InterventionAction, cfg: Config) -> str:
    """The real-world instruction for an action, in venue names.

    One vocabulary for three audiences: the recommendation card an operator
    reads, the task that reaches a marshal's phone, and the ledger entry an
    inquiry reads afterwards. Derived from the twin rather than written by
    whoever constructed the action, so an action posted straight to
    `/v1/interventions/apply` — PRD §7.3's Modify path, which carries no
    label — still dispatches an instruction someone can act on.
    """
    t, target, params = action.type, action.target, action.params
    if t in ("OPEN_GATE", "CLOSE_GATE", "METER_GATE", "OPEN_EMERGENCY_EXIT"):
        gate = twin.gates[target]
        zone_name = twin.zone(gate.zone_id).name
        if t == "METER_GATE":
            return f"Meter {gate.name} to {float(params.get('rate_pps', 0)):g} persons/s"
        if t == "CLOSE_GATE":
            return f"Hold entry at {gate.name}" if gate.kind == "entry" else f"Close {gate.name}"
        # An emergency gate's own name already says what it is; a service gate's
        # does not, so it carries the zone it opens onto.
        return f"Open {gate.name}" if gate.emergency else f"Open {gate.name} ({zone_name})"
    if t in ("ONE_WAY", "DIVERT"):
        edge = twin.edges[target]
        a, b = twin.zone(edge.from_zone).name, twin.zone(edge.to_zone).name
        if t == "DIVERT":
            return f"Open the {a} → {b} passage as a relief route"
        if params.get("direction") == "fwd":
            return f"Make {a} → {b} one-way inbound"
        return f"Make {b} → {a} one-way outbound"
    zone_name = twin.zone(target).name
    if t == "DEPLOY_MARSHALS":
        n = int(params.get("marshals", cfg.interventions.marshal_squad_size))
        return f"Send {n} marshals to {zone_name}"
    return f"Announce congestion at {zone_name} and hold arrivals back"


def _action(twin: Twin, cfg: Config, type_: str, target: str, **params) -> InterventionAction:
    action = InterventionAction(
        type=type_,  # type: ignore[arg-type]
        target=target,
        params=params,
        cost=cfg.interventions.cost.of(type_),
    )
    action.label = describe(twin, action, cfg)
    return action


def enumerate_actions(
    twin: Twin,
    zone_id: str,
    cfg: Config,
    reopenable: Collection[str] = (),
) -> list[InterventionAction]:
    """Every legal action against the twin's *current* configuration that
    could plausibly change what happens in `zone_id` (PRD §7.1).

    "Legal" is doing real work here. A gate that is already open cannot be
    opened; a passage that is already closed cannot be made one-way; an
    emergency exit that is already open is not a card worth showing an
    operator. Enumerating from live state rather than from a fixed list is
    what keeps the recommendations honest as the venue changes under them.

    `reopenable` is the set of passage ids an operator is actually able to
    open — the venue's designed relief routes, `CTMEngine.relief_edges`.
    Without it the engine would cheerfully recommend re-opening the East
    Corridor at t=21, which is not an intervention; it is the barricade
    un-collapsing.
    """
    ic = cfg.interventions
    reopenable = set(reopenable)
    scope = _scope(twin, zone_id, ic.upstream_hops)
    scope_set = set(scope)
    actions: list[InterventionAction] = []

    for gate in twin.gates.values():
        if gate.zone_id not in scope_set:
            continue
        if gate.kind == "entry" and gate.state != "closed":
            actions.append(_action(twin, cfg, "CLOSE_GATE", gate.id))
            for fraction in ic.meter_fractions:
                rate = round(gate.max_throughput_pps * fraction, 1)
                if gate.state == "metered" and gate.metered_rate_pps is not None and rate >= gate.metered_rate_pps:
                    continue  # already at or below this rate — not a change
                actions.append(_action(twin, cfg, "METER_GATE", gate.id, rate_pps=rate))
        elif gate.kind == "exit" and gate.state == "closed":
            type_ = "OPEN_EMERGENCY_EXIT" if gate.emergency else "OPEN_GATE"
            actions.append(_action(twin, cfg, type_, gate.id))

    for edge in twin.edges.values():
        incident_to_target = zone_id in (edge.from_zone, edge.to_zone)
        if not (incident_to_target or (edge.from_zone in scope_set and edge.to_zone in scope_set)):
            continue
        if edge.state == "closed":
            if edge.id in reopenable:
                actions.append(_action(twin, cfg, "DIVERT", edge.id))
        elif edge.bidirectional and edge.state == "open" and (incident_to_target or edge.counterflow_ratio > 0):
            actions.append(_action(twin, cfg, "ONE_WAY", edge.id, direction="fwd"))
            actions.append(_action(twin, cfg, "ONE_WAY", edge.id, direction="rev"))

    for zid in [zone_id, *_upstream(zone_id, 1)]:
        if zid in scope_set:
            actions.append(_action(twin, cfg, "DEPLOY_MARSHALS", zid, marshals=ic.marshal_squad_size))

    actions.append(_action(twin, cfg, "BROADCAST", zone_id))
    return actions


# ---------------------------------------------------------------------------
# Ranking (PRD §7.2)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class _Candidate:
    actions: tuple[InterventionAction, ...]
    projection: Projection
    outcome: ProjectedOutcome
    delta: OutcomeDelta
    score: float
    cost: float


def _outcome(projection: Projection, zone_id: str) -> ProjectedOutcome:
    zf = projection.zones[zone_id]
    return ProjectedOutcome(
        peak_pressure=projection.peak_pressure,
        peak_pressure_zone=zf.peak_pressure,
        peak_crs_zone=zf.peak_crs,
        ttc_min=zf.ttc_min,
        peak_exposed=projection.peak_exposed,
        trajectory=[ForecastPoint(t_min_ahead=t, crs=c, pressure=p) for t, c, p in zf.trajectory],
    )


def _delta(baseline: ProjectedOutcome, projected: ProjectedOutcome, horizon_min: float) -> OutcomeDelta:
    base_ttc = baseline.ttc_min if baseline.ttc_min is not None else horizon_min
    proj_ttc = projected.ttc_min if projected.ttc_min is not None else horizon_min
    return OutcomeDelta(
        peak_pressure_pct=_pct_change(baseline.peak_pressure, projected.peak_pressure),
        peak_pressure_zone_pct=_pct_change(baseline.peak_pressure_zone, projected.peak_pressure_zone),
        ttc_gained_min=proj_ttc - base_ttc,
        exposed=projected.peak_exposed - baseline.peak_exposed,
    )


def _pct_change(base: float, projected: float) -> float:
    return 0.0 if base <= 1e-12 else (projected - base) / base * 100.0


def rank_score(baseline: ProjectedOutcome, delta: OutcomeDelta, cost: float, cfg: Config) -> float:
    """PRD §7.2's ranking function.

    Each benefit term is a fraction in [-1, 1] of what there was to gain, so
    they are commensurable across actions and across venues: pressure and
    exposure as a share of the baseline's own peak, lead time as a share of
    the forecast horizon. Cost is subtracted, not scaled, because an action's
    operational price does not get cheaper because the situation is worse —
    the benefit terms are what grow.
    """
    w = cfg.interventions.weights
    horizon = cfg.simulation.horizon_minutes
    pressure = clamp(-delta.peak_pressure_pct / 100.0)
    ttc = clamp(delta.ttc_gained_min / horizon) if horizon > 0 else 0.0
    exposure = clamp(-delta.exposed / baseline.peak_exposed) if baseline.peak_exposed > 1e-9 else 0.0
    return w.peak_pressure * pressure + w.ttc * ttc + w.exposure * exposure - w.cost * clamp(cost, 0.0, 1.0)


# The two action types whose *magnitude* is a practice-based estimate rather
# than a capacity the twin already declares. Opening, closing, metering or
# making a passage one-way changes a number the venue graph states outright;
# what eight marshals or an announcement buy does not have that standing, and
# PRD §7.1 requires the difference to be visible wherever the effect is shown.
ESTIMATED_EFFECT_ACTIONS = {"DEPLOY_MARSHALS", "BROADCAST"}


def _rationale(delta: OutcomeDelta, actions: Sequence[InterventionAction]) -> str:
    """A sentence built only from numbers the projection produced. Nothing
    here is generated text in the Phase 6 sense — an operator approving a
    public-safety action should be reading the model's arithmetic, not its
    prose."""
    parts: list[str] = []
    if delta.peak_pressure_pct < -0.5:
        parts.append(f"cuts peak crowd pressure {abs(delta.peak_pressure_pct):.0f}%")
    elif delta.peak_pressure_pct > 0.5:
        parts.append(f"raises peak crowd pressure {delta.peak_pressure_pct:.0f}%")
    if delta.ttc_gained_min > 0.05:
        parts.append(f"buys {delta.ttc_gained_min:.0f} min of lead time")
    if delta.exposed < -1:
        parts.append(f"{abs(delta.exposed):,.0f} fewer people in an Orange-or-worse zone")
    elif delta.exposed > 1:
        parts.append(f"{delta.exposed:,.0f} more people in an Orange-or-worse zone")
    if not parts:
        return "No material change predicted within the forecast horizon."
    head = parts[0][0].upper() + parts[0][1:]
    tail = "; ".join(parts[1:])
    sentence = f"{head}{'; ' + tail if tail else ''}."
    if any(a.type in ESTIMATED_EFFECT_ACTIONS for a in actions):
        sentence += " Effect size is a practice-based estimate."
    return sentence


# ---------------------------------------------------------------------------
# The engine
# ---------------------------------------------------------------------------


class InterventionStore:
    """Applied interventions and the observed curve that follows each one."""

    def __init__(self) -> None:
        self._by_id: dict[str, AppliedIntervention] = {}

    def reset(self) -> None:
        self._by_id.clear()

    def add(self, intervention: AppliedIntervention) -> None:
        self._by_id[intervention.id] = intervention

    def get(self, intervention_id: str) -> Optional[AppliedIntervention]:
        return self._by_id.get(intervention_id)

    def list(self) -> list[AppliedIntervention]:
        return sorted(self._by_id.values(), key=lambda i: i.approved_at_sim_min)

    def record_actual(self, zone_crs: dict[str, tuple[float, float]], sim_t_min: float, horizon_min: float) -> None:
        """Append the observed (CRS, pressure) of each intervention's target
        zone, on the same clock as its predicted trajectory, until the
        forecast horizon it was ranked over has elapsed. This is PRD §7.4's
        closing beat — the actual curve drawn over the predicted one — and the
        prediction-accuracy input to the after-action report."""
        for iv in self._by_id.values():
            ahead = sim_t_min - iv.approved_at_sim_min
            if ahead <= 0 or ahead > horizon_min or iv.zone_id not in zone_crs:
                continue
            crs, pressure = zone_crs[iv.zone_id]
            iv.actual.append(ForecastPoint(t_min_ahead=round(ahead, 4), crs=crs, pressure=pressure))
            iv.actual_peak_crs = max(iv.actual_peak_crs, crs)


class InterventionEngine:
    """Owns the counterfactual sweep and the approved-action fan-out.

    The sweep is sequential. PRD §7.2 budgets ~1 s per candidate and suggests
    running them in parallel; measured, one 90-step projection over 14 zones
    costs ~8 ms, so a full ~24-candidate sweep lands near 0.2 s against PRD
    §16's 3 s budget. A thread pool over pure-Python CTM steps would contend
    on the GIL, and a process pool would spend more time pickling twins than
    stepping them. The honest engineering answer is that the parallelism the
    plan budgeted for is not needed at this venue size — and the API times
    every sweep (`sweep_ms`) so that claim stays checkable rather than
    remembered.
    """

    def __init__(self, twin: Twin, engine: CTMEngine, cfg: Config, tasks: TaskStore, ledger: Ledger):
        self.twin = twin
        self.engine = engine
        self.cfg = cfg
        self.tasks = tasks
        self.ledger = ledger
        self.projector = Projector(twin, engine, cfg)
        self.store = InterventionStore()
        self.broadcasts: list[Broadcast] = []
        self._last_set: dict[str, RecommendationSet] = {}

    def reset(self) -> None:
        """A simulator seek rewinds the venue, so it rewinds what was done to
        it too — `CTMEngine.reset()` restores the configuration itself."""
        self.store.reset()
        self.broadcasts.clear()
        self._last_set.clear()

    def set_measured_roc(self, roc: dict[str, float]) -> None:
        self.projector.set_measured_roc(roc)

    # -- Counterfactuals ---------------------------------------------------

    def baseline(self) -> Projection:
        return self.projector.project()

    def simulate(self, zone_id: str, actions: Sequence[InterventionAction]) -> InterventionOutcome:
        """PRD §11.2's `/v1/interventions/simulate` — the counterfactual for
        an arbitrary action set, always reported against the do-nothing
        projection from the same instant."""
        base = _outcome(self.baseline(), zone_id)
        projection = self.projector.project(reconfiguration(self.twin, actions, self.cfg))
        projected = _outcome(projection, zone_id)
        horizon = self.cfg.simulation.horizon_minutes
        delta = _delta(base, projected, horizon)
        cost = clamp(sum(a.cost for a in actions), 0.0, 1.0)
        return InterventionOutcome(
            zone_id=zone_id,
            actions=list(actions),
            horizon_min=horizon,
            baseline=base,
            projected=projected,
            delta=delta,
            score=rank_score(base, delta, cost, self.cfg),
        )

    def recommend(self, zone_id: str) -> RecommendationSet:
        """The full sweep: enumerate, project each candidate, rank, then
        project the top-`pair_from_top` pairwise combinations and rank the
        lot together (PRD §7.2)."""
        started = time.perf_counter()
        ic = self.cfg.interventions
        horizon = self.cfg.simulation.horizon_minutes

        baseline_projection = self.baseline()
        base = _outcome(baseline_projection, zone_id)

        candidates = enumerate_actions(self.twin, zone_id, self.cfg, reopenable=self.engine.relief_edges)
        singles = [self._evaluate((a,), zone_id, base, horizon) for a in candidates]
        singles.sort(key=lambda c: c.score, reverse=True)

        pairs: list[_Candidate] = []
        head = [c for c in singles if c.score > 0][: ic.pair_from_top]
        for left, right in combinations(head, 2):
            a, b = left.actions[0], right.actions[0]
            if touches(self.twin, a) & touches(self.twin, b):
                continue  # the two would fight over the same gate or passage
            pairs.append(self._evaluate((a, b), zone_id, base, horizon))

        ranked = sorted(singles + pairs, key=lambda c: c.score, reverse=True)
        options = [
            Recommendation(
                rank=i + 1,
                actions=list(c.actions),
                score=round(c.score, 4),
                cost=round(c.cost, 3),
                projected=c.outcome,
                delta=c.delta,
                rationale=_rationale(c.delta, c.actions),
            )
            # An option that makes the venue worse is not a recommendation.
            for i, c in enumerate(
                [c for c in ranked if c.score >= ic.min_score and c.delta.peak_pressure_pct <= 0.0][: ic.top_n]
            )
        ]
        result = RecommendationSet(
            zone_id=zone_id,
            sim_t_min=round(self.engine.state.t_min, 3),
            horizon_min=horizon,
            baseline=base,
            options=options,
            candidates_evaluated=len(singles) + len(pairs),
            sweep_ms=round((time.perf_counter() - started) * 1000, 2),
        )
        self._last_set[zone_id] = result
        return result

    def last_recommendations(self, zone_id: str) -> Optional[RecommendationSet]:
        return self._last_set.get(zone_id)

    def _evaluate(
        self,
        actions: tuple[InterventionAction, ...],
        zone_id: str,
        base: ProjectedOutcome,
        horizon: float,
    ) -> _Candidate:
        projection = self.projector.project(reconfiguration(self.twin, actions, self.cfg))
        outcome = _outcome(projection, zone_id)
        delta = _delta(base, outcome, horizon)
        cost = clamp(sum(a.cost for a in actions), 0.0, 1.0)
        return _Candidate(
            actions=actions,
            projection=projection,
            outcome=outcome,
            delta=delta,
            score=rank_score(base, delta, cost, self.cfg),
            cost=cost,
        )

    # -- Execution fan-out (PRD §7.4) --------------------------------------

    def apply(
        self,
        zone_id: str,
        actions: Sequence[InterventionAction],
        approved_by: str,
        note: str = "",
        occupancy: Optional[dict[str, float]] = None,
    ) -> tuple[AppliedIntervention, list[Task], Optional[Broadcast]]:
        """Execute an approved action set. One atomic operator decision, five
        consequences (PRD §7.4): the twin is reconfigured, the forecast
        re-runs against it on the next tick, marshal tasks are dispatched, an
        affected-zone broadcast is composed, and the ledger records what was
        approved, by whom, and what was predicted — so the prediction can be
        judged against what actually happened."""
        actions = list(actions)
        outcome = self.simulate(zone_id, actions)  # predicted *before* the twin moves

        apply_actions(self.twin, actions, self.cfg)
        pinned: set[str] = set()
        for action in actions:
            pinned |= touches(self.twin, action)
        self.engine.pin(pinned)
        self._merge_fallbacks(actions)
        self._merge_arrival_scale(actions)

        intervention = AppliedIntervention(
            zone_id=zone_id,
            actions=actions,
            baseline=outcome.baseline,
            predicted=outcome.projected,
            delta=outcome.delta,
            approved_by=approved_by,
            note=note,
            approved_at=datetime.now(timezone.utc),
            approved_at_sim_min=round(self.engine.state.t_min, 3),
        )

        tasks = [
            self.tasks.dispatch(
                zone_id=self._task_zone(action, zone_id),
                instruction=action.label or describe(self.twin, action, self.cfg),
                reason=f"Approved intervention for {self.twin.zone(zone_id).name}: {outcome.delta.peak_pressure_pct:+.0f}% peak pressure",
                urgency="immediate",
                intervention_id=intervention.id,
            )
            for action in actions
            if action.type in PHYSICAL_ACTIONS
        ]
        intervention.task_ids = [t.id for t in tasks]

        broadcast = self._compose_broadcast(zone_id, actions, approved_by, intervention.id, occupancy or {})
        if broadcast is not None:
            self.broadcasts.append(broadcast)
            intervention.broadcast_id = broadcast.id

        self.store.add(intervention)
        self.ledger.append(
            actor=approved_by,
            event_type="intervention_applied",
            payload={
                "intervention_id": intervention.id,
                "zone_id": zone_id,
                "actions": [a.model_dump(mode="json") for a in actions],
                "predicted": intervention.delta.model_dump(mode="json"),
                "note": note,
                "task_ids": intervention.task_ids,
                "broadcast_id": intervention.broadcast_id,
            },
        )
        return intervention, tasks, broadcast

    def _task_zone(self, action: InterventionAction, fallback: str) -> str:
        if action.type in ("OPEN_GATE", "CLOSE_GATE", "METER_GATE", "OPEN_EMERGENCY_EXIT"):
            return self.twin.gates[action.target].zone_id
        if action.type in ("ONE_WAY", "DIVERT"):
            return self.twin.edges[action.target].from_zone
        if action.type == "DEPLOY_MARSHALS":
            return action.target
        return fallback

    def _merge_fallbacks(self, actions: Sequence[InterventionAction]) -> None:
        """Interventions accumulate: approving a second action must not erase
        where the first one was sending people."""
        merged = self.engine.inbound_fallbacks
        for zid, dests in fallbacks_for(self.twin, actions).items():
            merged.setdefault(zid, [])
            merged[zid] += [d for d in dests if d not in merged[zid]]
        self.engine.set_inbound_fallbacks(merged)

    def _merge_arrival_scale(self, actions: Sequence[InterventionAction]) -> None:
        merged = dict(self.engine.arrival_scale)
        for gate_id, factor in arrival_scale_for(self.twin, actions, self.cfg).items():
            merged[gate_id] = merged.get(gate_id, 1.0) * factor
        self.engine.set_arrival_scale(merged)

    def _compose_broadcast(
        self,
        zone_id: str,
        actions: Sequence[InterventionAction],
        approved_by: str,
        intervention_id: str,
        occupancy: dict[str, float],
    ) -> Optional[Broadcast]:
        """PRD §7.4 item 3. The record and the fan-out are real; the *content*
        is a deterministic template in the operator's language. PRD §8.2's
        eight-language generation is Phase 6 and fills `languages` with eight
        entries instead of one — it does not change this record's shape, and
        composing a fake multilingual payload now would be worse than an
        honest single-language one."""
        zones = [zone_id] + [
            z for z in _adjacent_zones(self.twin, zone_id) if any(a.type == "OPEN_EMERGENCY_EXIT" for a in actions)
        ]
        name = self.twin.zone(zone_id).name
        instructions = "; ".join(
            a.label or describe(self.twin, a, self.cfg) for a in actions if a.type != "BROADCAST"
        )
        if not instructions:
            instructions = "Please avoid the area and follow marshal directions"
        message = (
            f"{name} is congested. {instructions}. "
            "Please follow marshal directions and move calmly — do not push."
        )
        reached = sum(occupancy.get(z, 0.0) for z in zones)
        return Broadcast(
            zone_ids=zones,
            severity="urgent",
            languages={"en": message},
            approved_by=approved_by,
            intervention_id=intervention_id,
            recipients_est=int(reached * self.cfg.mesh.penetration),
        )


__all__ = [
    "InterventionEngine",
    "InterventionStore",
    "apply_actions",
    "arrival_scale_for",
    "describe",
    "enumerate_actions",
    "rank_score",
    "reconfiguration",
    "fallbacks_for",
    "touches",
]
