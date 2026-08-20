"""
Cell Transmission Model crowd simulator (PRD §4.3, §5.4).

Each zone holds two sub-populations, `inbound` (heading toward the sanctum)
and `outbound` (heading back to an exit). Splitting occupancy this way — not
just a single headcount per zone — is what makes counterflow a first-class,
emergent quantity: at the East Corridor (Z05), inbound and outbound
populations physically share one passage and move in opposite directions,
which is exactly the geometry PRD §4.1 describes ("carries inbound darshan
queue AND outbound prasad-counter return traffic").

Per tick, for each zone/population with occupancy > 0:
  1. desired egress splits across that population's open next-hops,
     weighted by each hop's own capacity (more capacity draws more flow —
     this realises the PRD's unspecified "egress_propensity" term).
  2. every zone's *requested* inflow is summed across all senders, then
     rationed against that zone's remaining supply (jam_capacity - occupancy)
     if oversubscribed — this is what produces backup/compression when a
     downstream passage is closed, rather than an order-dependent update.
  3. flows are applied atomically (synchronous update).

This is the textbook CTM sending/receiving formulation (Daganzo 1994)
adapted from highway cells to a directed pedestrian zone graph.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field

from app.schemas import Observation, Scenario, ScenarioEvent
from app.twin import OUTSIDE, Twin

TICK_SECONDS = 2.0
JAM_DENSITY = 8.0  # p/m^2 — see Twin.jam_capacity_persons
WALKING_SPEED_MS = 1.34  # free-flow walking speed, m/s (PRD Appendix B)
DARSHAN_DWELL_SECONDS = 60.0  # avg. time at the sanctum before heading to prasad counter

# --- Velocity-fluctuation model (calibrated in Phase 2) ---------------------
#
# sigma^2_v is the quantity Helbing's crowd pressure P = rho * sigma^2_v is
# built on (PRD §6.2), and it is *not* the population-wide spread of walking
# speeds. It is the local, incoherent fluctuation of the velocity field —
# motion that does not go anywhere. Getting that distinction right is what
# lets the same density read "safe" when the crowd flows and "lethal" when it
# does not, which is the whole claim in PRD §6.2.
#
# Phase 1 emitted a two-point mixture variance at full walking speed, which is
# a coherent, zone-scale structure rather than a fluctuation, and landed two
# orders of magnitude above Helbing's scale (an empty corridor read P = 0.07,
# 3.5x the turbulence-onset threshold). This model replaces it with three
# additive components, each with its own physical story:
#
#   gait        pedestrians in a stream match their neighbours' pace, so local
#               dispersion is a small fraction of the mean speed — far smaller
#               than the ~0.15 coefficient of variation of *free* walking
#               speed. 0.06 is set so a smoothly-flowing crowd never exceeds
#               ~40% of P_crit at any density, i.e. flow alone never alarms.
#   counterflow opposing streams do generate real fluctuation where they
#               interpenetrate, but lane formation suppresses most of it;
#               scaled by the counterflow balance 4p(1-p).
#   push        the crush signature: a crowd in contact (crowding) with demand
#               it cannot serve (frustration). Set so a fully jammed, fully
#               blocked cell reads sigma_v ~ 0.09 m/s, giving P ~ 0.09 s^-2 at
#               jam density — well inside the 0.02-0.05 band Helbing found at
#               fatal crowd disasters.
#
# These are calibration constants, not measurements. See docs/RISK_MODEL.md.
GAIT_DISPERSION = 0.06  # sigma_v / speed, coherent flow
COUNTERFLOW_DISPERSION = 0.12  # sigma_v / speed, at perfectly balanced counterflow
PUSH_DISPERSION = 0.08  # sigma_v / free walking speed, at full crush

# Fixed routing template for this venue's linear pilgrimage layout (PRD §4.1).
# A zone absent from a table has no outflow of that population type — either
# because it's terminal (Z08 converts to outbound instead, handled in code)
# or because nothing routes that population there in the baseline scenario.
INBOUND_NEXT: dict[str, list[str]] = {
    "Z11": ["Z01"],
    "Z12": ["Z02"],
    "Z01": ["Z03"],
    "Z02": ["Z03"],
    "Z03": ["Z04"],
    "Z04": ["Z05", "Z10"],  # Z10 (West Lawn) only draws flow once opened
    "Z05": ["Z06"],
    "Z06": ["Z07"],
    "Z07": ["Z08"],
}
OUTBOUND_NEXT: dict[str, list[str]] = {
    "Z08": ["Z09"],  # post-darshan conversion (see the dwell mechanic below) heads to the prasad counter
    "Z09": ["Z06"],
    "Z06": ["Z05"],
    "Z05": ["Z04", "Z14"],  # Z14 only reachable once the emergency link opens
    "Z04": [OUTSIDE],
    "Z14": [OUTSIDE],
}


@dataclass
class ZoneTick:
    """One zone's kinematic state for one tick — this is what becomes an
    Observation. Risk fields (pressure, CRS, ...) are not computed here;
    that is the risk engine's job (Phase 2)."""

    zone_id: str
    occupancy_inbound: float
    occupancy_outbound: float
    count: int
    density: float
    velocity: tuple[float, float]
    speed_var: float
    divergence: float
    counterflow: float  # kappa — share of movement opposing the dominant direction
    throughflow: float  # Q, persons/s discharged this tick
    motion_mix: dict[str, float]  # what the phone mesh would report (still/walking/jostling)
    frustration: float  # 0-1 share of movement demand the venue could not serve
    flow_in: float
    flow_out: float


@dataclass
class SimState:
    t_min: float = 0.0
    occupancy: dict[str, dict[str, float]] = field(default_factory=dict)
    cumulative_arrivals: float = 0.0
    cumulative_departures: float = 0.0  # people who completed their visit and exited via a gate
    applied_events: set[int] = field(default_factory=set)


class CTMEngine:
    def __init__(self, twin: Twin, scenario: Scenario, tick_seconds: float = TICK_SECONDS):
        self.twin = twin
        self.scenario = scenario
        # The forecaster (app/sim/propagate.py) runs the same engine on a
        # coarser step to cover a 15-minute horizon cheaply, so dt is an
        # instance property rather than a module constant.
        self.tick_seconds = tick_seconds
        self.state = SimState(occupancy={zid: {"inbound": 0.0, "outbound": 0.0} for zid in twin.zone_ids()})
        self._arrivals_by_gate = self._group_arrivals()
        self._directions = self._precompute_flow_directions()
        # Scenario events mutate twin.edges[...].state/counterflow_ratio and
        # twin.gates[...].state in place — reset() must undo that too, or a
        # replay after the barricade event would start from a twin that's
        # already "closed" (PRD §11.3's /v1/sim/control seek/reset would be
        # silently wrong without this).
        self._edge_snapshot = {eid: (e.state, e.counterflow_ratio, e.specific_flow) for eid, e in twin.edges.items()}
        self._gate_snapshot = {gid: g.state for gid, g in twin.gates.items()}
        self._baseline_discharge = self._precompute_baseline_discharge()
        # Set by the intervention engine (Phase 5) — see set_inbound_fallbacks
        # and pin() below.
        self._inbound_fallbacks: dict[str, list[str]] = {}
        self._pinned: set[str] = set()
        self._arrival_scale: dict[str, float] = {}

    def reset(self) -> None:
        self.state = SimState(occupancy={zid: {"inbound": 0.0, "outbound": 0.0} for zid in self.twin.zone_ids()})
        for eid, (state, ratio, flow) in self._edge_snapshot.items():
            self.twin.edges[eid].state = state
            self.twin.edges[eid].counterflow_ratio = ratio
            self.twin.edges[eid].specific_flow = flow
        for gid, state in self._gate_snapshot.items():
            self.twin.gates[gid].state = state
        self._inbound_fallbacks = {}
        self._pinned = set()
        self._arrival_scale = {}

    # -- Reconfiguration (used by the forecaster and, in Phase 5, by the
    # counterfactual sweep: same engine, different starting state) ----------

    def set_scenario(self, scenario: Scenario) -> None:
        """Swap the scripted future without touching the venue configuration.
        The forecaster uses this to run "what happens from here if nothing
        else changes", which is a different scenario from the one being
        replayed even though it starts from the same instant."""
        self.scenario = scenario
        self._arrivals_by_gate = self._group_arrivals()
        self.state.applied_events = set()

    def set_inbound_fallbacks(self, fallbacks: dict[str, list[str]]) -> None:
        """Where the *inbound* population is directed when its way forward is
        blocked, per zone.

        The venue's pilgrimage routing (`INBOUND_NEXT`) is where people are
        trying to go, and it is deliberately not a function of the venue's
        state: a crowd heading for the sanctum does not spontaneously turn
        around when the passage ahead closes. That is not a modelling
        shortcut, it is the mechanism — people at the back keep pushing
        forward because they cannot see the barricade, which is precisely why
        a blocked corridor becomes a crush rather than a queue.

        Turning a packed crowd around takes marshals, announcements and
        somewhere to send them, and that is exactly what an intervention
        supplies. So these destinations are a **fallback, not an addition**:
        they are used only by a population with no passable primary
        destination left. A zone that is still flowing normally ignores them
        entirely, which is what stops "open Emergency Exit E3" from draining
        a courtyard that was never in trouble and over-crediting itself for
        it.

        Never touches `_baseline_discharge` or the flow axis, both of which
        describe the venue as designed.
        """
        self._inbound_fallbacks = {zid: list(dests) for zid, dests in fallbacks.items() if dests}

    def set_arrival_scale(self, scale: dict[str, float]) -> None:
        """Per-entry-gate multipliers on the scenario's arrival rates.

        The scenario says how many people show up; an intervention can change
        that without the venue's configuration changing at all — a broadcast
        asking people to stay away is exactly that (PRD §7.1's "-10% arrival
        rate to zone"). Kept separate from the arrival profile so the scenario
        stays the authored ground truth and the intervention stays visible as
        a modifier on top of it.
        """
        self._arrival_scale = {g: f for g, f in scale.items() if f != 1.0}

    @property
    def arrival_scale(self) -> dict[str, float]:
        return dict(self._arrival_scale)

    @property
    def inbound_fallbacks(self) -> dict[str, list[str]]:
        return {zid: list(dests) for zid, dests in self._inbound_fallbacks.items()}

    @property
    def relief_edges(self) -> set[str]:
        """Passages the venue was built with but does not normally use.

        `EdgeState == "closed"` means two very different things, and only one
        of them is an operator's to change. A passage that is closed in the
        venue's *design* — the West Lawn link, the East Corridor's relief link
        to the assembly ground — is a relief route somebody can be sent to
        unlock. A passage that is closed because a scenario event closed it is
        a barricade that collapsed, and offering "re-open the East Corridor"
        as a recommended intervention would be offering to undo a structural
        failure. The construction-time snapshot is what tells the two apart.
        """
        return {eid for eid, snap in self._edge_snapshot.items() if snap[0] == "closed"}

    def pin(self, target_ids: set[str]) -> None:
        """Edge/gate ids an operator has taken manual control of.

        A scenario is a script for what the world does when nobody
        intervenes. Once an operator has made the East Corridor one-way, the
        scripted "people push back against the arriving crowd" event on that
        same passage is not a fact the intervention has to survive — it is a
        consequence the intervention prevented. Replaying it anyway would let
        the script silently undo an approved action, which would make every
        predicted-vs-actual comparison in the ledger a lie. Pinned targets
        keep their operator-set configuration; scenario events aimed at them
        are consumed and skipped.
        """
        self._pinned |= set(target_ids)

    @property
    def pinned(self) -> set[str]:
        return set(self._pinned)

    def seed(self, occupancy: dict[str, dict[str, float]], t_min: float = 0.0) -> None:
        """Start from someone else's crowd. Copied, not aliased — a forecast
        that mutated the live simulation's occupancy would be a very expensive
        bug to find."""
        self.state = SimState(
            t_min=t_min,
            occupancy={zid: dict(pops) for zid, pops in occupancy.items()},
        )

    def current_arrival_rates(self) -> dict[str, float]:
        """Arrival rate in persons/s at each entry gate, right now."""
        return {
            gid: self._active_rate(gid, self.state.t_min)
            for gid, gate in self.twin.gates.items()
            if gate.kind == "entry"
        }

    # -- Setup -------------------------------------------------------------

    def _group_arrivals(self) -> dict[str, list[tuple[float, float]]]:
        by_gate: dict[str, list[tuple[float, float]]] = {}
        for step in self.scenario.arrival_profile:
            by_gate.setdefault(step.gate, []).append((step.t_min, step.rate_pps))
        for steps in by_gate.values():
            steps.sort(key=lambda p: p[0])
        return by_gate

    def _active_rate(self, gate_id: str, t_min: float) -> float:
        steps = self._arrivals_by_gate.get(gate_id, [])
        rate = 0.0
        for t0, r in steps:
            if t0 <= t_min:
                rate = r
            else:
                break
        return rate * self._arrival_scale.get(gate_id, 1.0)

    def _precompute_baseline_discharge(self) -> dict[str, dict[str, float]]:
        """Per zone and population, the flow the venue was *designed* to let
        that population leave at, persons/s.

        "Designed" means the baseline configuration the twin was loaded with,
        before any scenario event or operator intervention: a passage that
        starts closed (the West Lawn link, the emergency exits) was never part
        of the zone's discharge capacity and its absence is not a blockage,
        whereas the East Corridor's onward passage was — so when a barricade
        closes it, the demand it used to carry becomes *unserved*, which is
        exactly the quantity `frustration` measures below."""
        baseline_state = {eid: snap[0] for eid, snap in self._edge_snapshot.items()}
        discharge: dict[str, dict[str, float]] = {}
        for zid in self.twin.zone_ids():
            per_pop: dict[str, float] = {}
            for pop, table in (("inbound", INBOUND_NEXT), ("outbound", OUTBOUND_NEXT)):
                total = 0.0
                for dest in table.get(zid, []):
                    if dest == OUTSIDE:
                        total += sum(
                            g.max_throughput_pps
                            for g in self.twin.gates.values()
                            if g.zone_id == zid and g.kind == "exit" and self._gate_snapshot[g.id] != "closed"
                        )
                        continue
                    edge = self.twin.edge_between(zid, dest)
                    if edge is not None and baseline_state[edge.id] != "closed":
                        total += self.twin.edge_capacity_pps(edge)
                per_pop[pop] = total
            discharge[zid] = per_pop
        return discharge

    def _precompute_flow_directions(self) -> dict[str, tuple[float, float]]:
        """Unit vector per zone = direction toward its primary downstream
        neighbour, in local metres. Falls back to the reverse of the
        outbound direction for zones with no inbound successor, and to
        (0, 0) for zones with neither (e.g. Z13 Medical — no scripted
        through-traffic, so it has no meaningful flow axis)."""
        dirs: dict[str, tuple[float, float]] = {}
        for zid in self.twin.zone_ids():
            target = None
            sign = 1.0
            if INBOUND_NEXT.get(zid):
                target = INBOUND_NEXT[zid][0]
            elif OUTBOUND_NEXT.get(zid) and OUTBOUND_NEXT[zid][0] != OUTSIDE:
                target = OUTBOUND_NEXT[zid][0]
                sign = -1.0  # outbound successor is "behind" the inbound axis
            if target is None:
                dirs[zid] = (0.0, 0.0)
                continue
            cx, cy = self.twin.zone_centroid_m(zid)
            tx, ty = self.twin.zone_centroid_m(target)
            dx, dy = tx - cx, ty - cy
            norm = math.hypot(dx, dy) or 1.0
            dirs[zid] = (sign * dx / norm, sign * dy / norm)
        return dirs

    # -- Event application ---------------------------------------------------

    def _apply_due_events(self) -> None:
        for i, ev in enumerate(self.scenario.events):
            if i in self.state.applied_events or ev.t_min > self.state.t_min:
                continue
            self._apply_event(ev)
            self.state.applied_events.add(i)

    def _apply_event(self, ev: ScenarioEvent) -> None:
        if (ev.edge or ev.gate) in self._pinned:
            return  # under operator control — see pin()
        if ev.type == "edge_state" and ev.edge and ev.state:
            self.twin.edges[ev.edge].state = ev.state  # type: ignore[assignment]
        elif ev.type == "gate_state" and ev.gate and ev.state:
            self.twin.gates[ev.gate].state = ev.state  # type: ignore[assignment]
        elif ev.type == "counterflow" and ev.edge and ev.ratio is not None:
            self.twin.edges[ev.edge].counterflow_ratio = ev.ratio

    # -- One tick ------------------------------------------------------------

    def step(self) -> dict[str, ZoneTick]:
        self._apply_due_events()
        dt = self.tick_seconds
        occ = self.state.occupancy

        # 1) Requested flow: {(zone,pop) -> {dest -> persons}}
        requested: dict[tuple[str, str], dict[str, float]] = {}
        for zid in self.twin.zone_ids():
            for pop, table in (("inbound", INBOUND_NEXT), ("outbound", OUTBOUND_NEXT)):
                available = occ[zid][pop]
                if available <= 0:
                    continue
                candidates = [d for d in table.get(zid, []) if self._passable(zid, d)]
                if not candidates and pop == "inbound":
                    # Nowhere left to go: an intervention may have told these
                    # people where to go instead — see set_inbound_fallbacks.
                    candidates = [d for d in self._inbound_fallbacks.get(zid, []) if self._passable(zid, d)]
                if not candidates:
                    continue
                caps = {d: self._leg_capacity_pps(zid, d) * dt for d in candidates}
                total_cap = sum(caps.values())
                if total_cap <= 0:
                    continue
                split: dict[str, float] = {}
                for d in candidates:
                    weight = caps[d] / total_cap
                    split[d] = min(available * weight, caps[d])
                requested[(zid, pop)] = split

        # 1b) Scripted arrivals request flow from OUTSIDE into their gate's zone.
        arrival_requests: dict[str, float] = {}
        for gate_id, gate in self.twin.gates.items():
            if gate.kind != "entry":
                continue
            rate = self._active_rate(gate_id, self.state.t_min)
            if rate <= 0:
                continue
            cap = self.twin.gate_capacity_pps(gate) * dt
            arrival_requests[gate.zone_id] = arrival_requests.get(gate.zone_id, 0.0) + min(rate * dt, cap)

        # 2) Ration by destination supply.
        requested_in: dict[str, float] = {}
        for (zid, pop), split in requested.items():
            for d, amt in split.items():
                if d == OUTSIDE:
                    continue
                requested_in[d] = requested_in.get(d, 0.0) + amt
        for zid, amt in arrival_requests.items():
            requested_in[zid] = requested_in.get(zid, 0.0) + amt

        scale: dict[str, float] = {}
        for zid, req in requested_in.items():
            supply = max(0.0, self.twin.jam_capacity_persons(zid) - (occ[zid]["inbound"] + occ[zid]["outbound"]))
            scale[zid] = 1.0 if req <= supply or req == 0 else supply / req

        # 2b) Movement demand this tick, per zone: what the population wanted
        # to do, whether or not the venue let it. `want_leave` is the
        # baseline-designed discharge (see _precompute_baseline_discharge) so a
        # closed passage shows up as blocked demand rather than as no demand.
        want_leave: dict[str, float] = {}
        for zid in self.twin.zone_ids():
            total = 0.0
            for pop in ("inbound", "outbound"):
                cap = self._baseline_discharge[zid][pop] * dt
                total += min(occ[zid][pop], cap)
            want_leave[zid] = total

        # 3) Apply flows atomically.
        flow_in: dict[str, float] = {zid: 0.0 for zid in self.twin.zone_ids()}
        flow_out: dict[str, float] = {zid: 0.0 for zid in self.twin.zone_ids()}

        for (zid, pop), split in requested.items():
            for d, amt in split.items():
                actual = amt if d == OUTSIDE else amt * scale.get(d, 1.0)
                occ[zid][pop] -= actual
                flow_out[zid] += actual
                if d != OUTSIDE:
                    # Population type is conserved on transit; the only
                    # inbound->outbound conversion is the darshan dwell below.
                    occ[d][pop] += actual
                    flow_in[d] += actual
                else:
                    self.state.cumulative_departures += actual

        for zid, amt in arrival_requests.items():
            actual = amt * scale.get(zid, 1.0)
            occ[zid]["inbound"] += actual
            flow_in[zid] += actual
            self.state.cumulative_arrivals += actual

        # 3b) Darshan dwell: a fraction of Z08's inbound convert to outbound
        # each tick (average time spent at the sanctum before moving on).
        if "Z08" in occ:
            conv = occ["Z08"]["inbound"] * min(1.0, dt / DARSHAN_DWELL_SECONDS)
            occ["Z08"]["inbound"] -= conv
            occ["Z08"]["outbound"] += conv

        self.state.t_min += dt / 60.0

        # 4) Per-zone kinematics for this tick — what a sensor watching this
        # zone would report. See the velocity-fluctuation model at the top of
        # the module for why sigma^2_v is built the way it is.
        ticks: dict[str, ZoneTick] = {}
        for zid in self.twin.zone_ids():
            zone = self.twin.zone(zid)
            n_in, n_out = occ[zid]["inbound"], occ[zid]["outbound"]
            total = n_in + n_out
            density = total / zone.area_m2
            crowding = min(1.0, density / JAM_DENSITY)
            speed_scale = max(0.0, 1.0 - total / self.twin.jam_capacity_persons(zid))
            speed = WALKING_SPEED_MS * speed_scale
            dx, dy = self._directions.get(zid, (0.0, 0.0))

            if total > 0:
                p_in = n_in / total
                net = 2 * p_in - 1  # +1 pure inbound, -1 pure outbound
                # kappa: the share of movement running against the dominant
                # direction. 0 when everyone travels the same way, 1 when the
                # two streams are perfectly balanced (PRD §6.1).
                counterflow = 1.0 - abs(net)
            else:
                net = 0.0
                counterflow = 0.0
            # 4 p(1-p), the variance factor of the same two-point mixture.
            counterflow_balance = counterflow * (2.0 - counterflow)

            # Movement demand the venue could not serve, in either direction:
            # people who wanted to leave and could not, plus people who wanted
            # to enter and were turned away by a full cell. This is what
            # separates a corridor with a barricade across it from a queue that
            # is merely long.
            demand = want_leave[zid] + requested_in.get(zid, 0.0)
            unserved = max(0.0, want_leave[zid] - flow_out[zid]) + max(
                0.0, requested_in.get(zid, 0.0) - flow_in[zid]
            )
            frustration = min(1.0, unserved / demand) if demand > 1e-9 else 0.0

            speed_var = (
                (GAIT_DISPERSION * speed) ** 2
                + (COUNTERFLOW_DISPERSION * speed) ** 2 * counterflow_balance
                + (PUSH_DISPERSION * WALKING_SPEED_MS) ** 2 * crowding * frustration
            )
            velocity = (dx * speed * net, dy * speed * net)
            divergence = -((flow_in[zid] - flow_out[zid]) / dt) / max(total, 1.0)

            # What the phone mesh would classify (PRD §5.2): people making
            # progress are walking; the rest are jostling if they are packed
            # tightly enough to be in contact, and merely still if they are not.
            motion_mix = {
                "walking": 1.0 - frustration,
                "jostling": frustration * crowding,
                "still": frustration * (1.0 - crowding),
            }

            ticks[zid] = ZoneTick(
                zone_id=zid,
                occupancy_inbound=n_in,
                occupancy_outbound=n_out,
                count=round(total),
                density=density,
                velocity=velocity,
                speed_var=speed_var,
                divergence=divergence,
                counterflow=counterflow,
                throughflow=flow_out[zid] / dt,
                motion_mix=motion_mix,
                frustration=frustration,
                flow_in=flow_in[zid],
                flow_out=flow_out[zid],
            )
        return ticks

    # -- Helpers ---------------------------------------------------------

    def _passable(self, from_zone: str, to_zone: str) -> bool:
        if to_zone == OUTSIDE:
            return any(
                g.zone_id == from_zone and g.kind == "exit" and g.state != "closed"
                for g in self.twin.gates.values()
            )
        edge = self.twin.edge_between(from_zone, to_zone)
        if edge is None:
            return False
        direction = "fwd" if edge.from_zone == from_zone else "rev"
        return self.twin._edge_state(edge, direction) == "open"

    def _leg_capacity_pps(self, from_zone: str, to_zone: str) -> float:
        if to_zone == OUTSIDE:
            return sum(
                self.twin.gate_capacity_pps(g)
                for g in self.twin.gates.values()
                if g.zone_id == from_zone and g.kind == "exit"
            )
        edge = self.twin.edge_between(from_zone, to_zone)
        if edge is None:
            return 0.0
        cap = self.twin.edge_capacity_pps(edge)
        if edge.counterflow_ratio:
            cap *= 1.0 - edge.counterflow_ratio
        return cap

    def to_observations(self, ticks: dict[str, ZoneTick]) -> list[Observation]:
        """Lane C: the synthetic swarm reporting through the same door as every
        other sensor (PRD §5.4). Rounding is deliberate — a real sensor does not
        report 14 significant figures, and it keeps the WS payload small."""
        obs = []
        for zt in ticks.values():
            obs.append(
                Observation(
                    zone_id=zt.zone_id,
                    source_id="sim",
                    modality="sim",
                    count=zt.count,
                    density=round(zt.density, 4),
                    velocity=(round(zt.velocity[0], 4), round(zt.velocity[1], 4)),
                    speed_var=round(zt.speed_var, 6),
                    divergence=round(zt.divergence, 6),
                    motion_mix={k: round(v, 4) for k, v in zt.motion_mix.items()},
                    counterflow=round(zt.counterflow, 4),
                    throughflow=round(zt.throughflow, 4),
                    coverage=1.0,
                    confidence=1.0,
                )
            )
        return obs
