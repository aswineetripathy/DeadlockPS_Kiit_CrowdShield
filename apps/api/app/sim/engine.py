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

# speed_var below is a *relative* signal — correctly near-zero when free
# flowing, correctly rising under counterflow (see the two-point mixture
# variance in the per-zone loop) — but its absolute scale is NOT pre-tuned
# against Helbing's real-world P_crit = 0.02 s^-2 (PRD §6.2). That
# calibration is risk.py's job in Phase 2, via the tunable weights already
# reserved in PRD Appendix B (p_crit, weights.pressure, rho_crit). Do not
# treat this constant as physically calibrated.
BASELINE_SPEED_VARIANCE = 0.05  # (m/s)^2 — gait variability even in free flow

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
    def __init__(self, twin: Twin, scenario: Scenario):
        self.twin = twin
        self.scenario = scenario
        self.state = SimState(occupancy={zid: {"inbound": 0.0, "outbound": 0.0} for zid in twin.zone_ids()})
        self._arrivals_by_gate = self._group_arrivals()
        self._directions = self._precompute_flow_directions()
        # Scenario events mutate twin.edges[...].state/counterflow_ratio and
        # twin.gates[...].state in place — reset() must undo that too, or a
        # replay after the barricade event would start from a twin that's
        # already "closed" (PRD §11.3's /v1/sim/control seek/reset would be
        # silently wrong without this).
        self._edge_snapshot = {eid: (e.state, e.counterflow_ratio) for eid, e in twin.edges.items()}
        self._gate_snapshot = {gid: g.state for gid, g in twin.gates.items()}

    def reset(self) -> None:
        self.state = SimState(occupancy={zid: {"inbound": 0.0, "outbound": 0.0} for zid in self.twin.zone_ids()})
        for eid, (state, ratio) in self._edge_snapshot.items():
            self.twin.edges[eid].state = state
            self.twin.edges[eid].counterflow_ratio = ratio
        for gid, state in self._gate_snapshot.items():
            self.twin.gates[gid].state = state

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
        return rate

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
        if ev.type == "edge_state" and ev.edge and ev.state:
            self.twin.edges[ev.edge].state = ev.state  # type: ignore[assignment]
        elif ev.type == "gate_state" and ev.gate and ev.state:
            self.twin.gates[ev.gate].state = ev.state  # type: ignore[assignment]
        elif ev.type == "counterflow" and ev.edge and ev.ratio is not None:
            self.twin.edges[ev.edge].counterflow_ratio = ev.ratio

    # -- One tick ------------------------------------------------------------

    def step(self) -> dict[str, ZoneTick]:
        self._apply_due_events()
        dt = TICK_SECONDS
        occ = self.state.occupancy

        # 1) Requested flow: {(zone,pop) -> {dest -> persons}}
        requested: dict[tuple[str, str], dict[str, float]] = {}
        for zid in self.twin.zone_ids():
            for pop, table in (("inbound", INBOUND_NEXT), ("outbound", OUTBOUND_NEXT)):
                available = occ[zid][pop]
                if available <= 0:
                    continue
                candidates = [d for d in table.get(zid, []) if self._passable(zid, d)]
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

        # 4) Per-zone kinematics for this tick.
        ticks: dict[str, ZoneTick] = {}
        for zid in self.twin.zone_ids():
            zone = self.twin.zone(zid)
            n_in, n_out = occ[zid]["inbound"], occ[zid]["outbound"]
            total = n_in + n_out
            density = total / zone.area_m2
            speed_scale = max(0.0, 1.0 - total / self.twin.jam_capacity_persons(zid))
            speed = WALKING_SPEED_MS * speed_scale
            dx, dy = self._directions.get(zid, (0.0, 0.0))

            if total > 0:
                net = (n_in - n_out) / total  # +1 pure inbound, -1 pure outbound
                p_in = n_in / total
                # Exact variance of a two-point mixture: person moves at
                # +speed (inbound) w.p. p_in, or -speed (outbound) w.p. 1-p_in.
                mix_var = p_in * (1 - p_in) * (2 * speed) ** 2
            else:
                net = 0.0
                mix_var = 0.0

            velocity = (dx * speed * net, dy * speed * net)
            speed_var = BASELINE_SPEED_VARIANCE + mix_var
            divergence = -((flow_in[zid] - flow_out[zid]) / dt) / max(total, 1.0)

            ticks[zid] = ZoneTick(
                zone_id=zid,
                occupancy_inbound=n_in,
                occupancy_outbound=n_out,
                count=round(total),
                density=density,
                velocity=velocity,
                speed_var=speed_var,
                divergence=divergence,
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
                    speed_var=round(zt.speed_var, 4),
                    divergence=round(zt.divergence, 5),
                    coverage=1.0,
                    confidence=1.0,
                )
            )
        return obs
