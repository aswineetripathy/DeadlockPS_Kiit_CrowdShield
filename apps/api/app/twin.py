"""
Digital twin — loads the venue graph and exposes zone/edge/gate accessors
and capacity computations (PRD §4.1, §4.3). Built on NetworkX so routing
(Phase 5, risk-weighted A*) and the CTM simulator both work off one graph.

The graph is directed: each bidirectional Edge becomes two directed
NetworkX edges (one per direction) so the CTM can hold independent
demand/supply state per direction. Gates are boundary nodes: a synthetic
"OUTSIDE" node connects to each gate's zone.
"""

from __future__ import annotations

import json
import math
from pathlib import Path

import networkx as nx

from app.schemas import Edge, Gate, TwinVenue, Zone

OUTSIDE = "OUTSIDE"
M_PER_DEG_LAT = 111_320.0


class Twin:
    """Wraps a TwinVenue with a NetworkX DiGraph and lookup helpers."""

    def __init__(self, venue: TwinVenue):
        self.venue = venue
        self.zones: dict[str, Zone] = {z.id: z for z in venue.zones}
        self.edges: dict[str, Edge] = {e.id: e for e in venue.edges}
        self.gates: dict[str, Gate] = {g.id: g for g in venue.gates}
        self.graph = self._build_graph()
        self._m_per_deg_lon = M_PER_DEG_LAT * math.cos(math.radians(venue.origin_lat))
        self._centroid_cache: dict[str, tuple[float, float]] = {}
        # Which passages touch which zone is fixed by the venue's geometry;
        # only their *state* changes. Resolving it once turns what was a
        # NetworkX edge-view walk per zone per forecast step into a list scan.
        self._incident: dict[str, list[Edge]] = {
            zid: [e for e in venue.edges if e.from_zone == zid or e.to_zone == zid] for zid in self.zones
        }

    @classmethod
    def load(cls, path: str | Path) -> "Twin":
        data = json.loads(Path(path).read_text())
        return cls(TwinVenue(**data))

    def clone(self) -> "Twin":
        """An independent copy, graph and all. The forecaster mutates edge and
        gate state while it explores the future, and must not be able to touch
        the live venue while doing it."""
        return Twin(self.venue.model_copy(deep=True))

    def sync_configuration_from(self, other: "Twin") -> None:
        """Adopt another twin's edge/gate configuration without rebuilding the
        graph — how the forecaster picks up the venue's current state (a closed
        barricade, a metered gate) at the start of each projection, and how
        the counterfactual sweep returns its scratch twin to the live
        configuration between candidates.

        This must cover *every* mutable configuration field, not just the ones
        scenarios happen to touch: `DEPLOY_MARSHALS` raises `specific_flow`
        (PRD §7.1's "+12% edge throughput"), so a sweep that did not restore it
        would carry one candidate's marshals into the next candidate's
        projection and quietly inflate everything ranked after it.
        """
        for eid, edge in self.edges.items():
            src = other.edges[eid]
            edge.state = src.state
            edge.counterflow_ratio = src.counterflow_ratio
            edge.specific_flow = src.specific_flow
        for gid, gate in self.gates.items():
            src_g = other.gates[gid]
            gate.state = src_g.state
            gate.metered_rate_pps = src_g.metered_rate_pps

    def _build_graph(self) -> nx.DiGraph:
        g = nx.DiGraph()
        g.add_node(OUTSIDE, kind="outside")
        for zone in self.venue.zones:
            g.add_node(zone.id, kind="zone", zone=zone)

        for edge in self.venue.edges:
            g.add_edge(edge.from_zone, edge.to_zone, kind="edge", edge=edge, direction="fwd")
            if edge.bidirectional:
                g.add_edge(edge.to_zone, edge.from_zone, kind="edge", edge=edge, direction="rev")

        for gate in self.venue.gates:
            if gate.kind == "entry":
                g.add_edge(OUTSIDE, gate.zone_id, kind="gate", gate=gate)
            else:  # exit
                g.add_edge(gate.zone_id, OUTSIDE, kind="gate", gate=gate)

        return g

    # -- Accessors -----------------------------------------------------

    def zone(self, zone_id: str) -> Zone:
        return self.zones[zone_id]

    def edge_between(self, from_zone: str, to_zone: str) -> Edge | None:
        """The Edge object connecting two zones, regardless of which
        direction it was authored in (bidirectional edges are stored once)."""
        data = self.graph.get_edge_data(from_zone, to_zone)
        if data and data.get("kind") == "edge":
            return data["edge"]
        return None

    def zone_ids(self) -> list[str]:
        return list(self.zones.keys())

    def neighbors_out(self, zone_id: str) -> list[str]:
        """Zones (and OUTSIDE) reachable directly from this zone, honouring
        edge/gate state — closed passages are excluded."""
        out = []
        for _, nbr, data in self.graph.out_edges(zone_id, data=True):
            if data["kind"] == "edge" and self._edge_state(data["edge"], data["direction"]) == "closed":
                continue
            if data["kind"] == "gate" and data["gate"].state == "closed":
                continue
            out.append(nbr)
        return out

    @staticmethod
    def _edge_state(edge: Edge, direction: str) -> str:
        """Resolve an edge's directional passability. `closed` blocks both
        directions; `one_way_fwd`/`one_way_rev` block the opposing direction."""
        if edge.state == "closed":
            return "closed"
        if edge.state == "one_way_fwd" and direction == "rev":
            return "closed"
        if edge.state == "one_way_rev" and direction == "fwd":
            return "closed"
        return "open"

    # -- Capacity --------------------------------------------------------

    def edge_capacity_pps(self, edge: Edge) -> float:
        """Max sustained flow across an edge, persons/s (PRD §4.3)."""
        return edge.width_m * edge.specific_flow

    def gate_capacity_pps(self, gate: Gate) -> float:
        if gate.state == "closed":
            return 0.0
        if gate.state == "metered" and gate.metered_rate_pps is not None:
            return min(gate.metered_rate_pps, gate.max_throughput_pps)
        return gate.max_throughput_pps

    def controlling_edge(self, zone_id: str) -> Edge | None:
        """The open outgoing passage that governs how fast this zone can
        discharge — the narrowest one, because a zone drains no faster than
        its tightest exit. `Q` (throughflow, PRD §6.1) is measured across it,
        and it is what an operator means by "the bottleneck at Z05"."""
        out = [
            data["edge"]
            for _, _, data in self.graph.out_edges(zone_id, data=True)
            if data["kind"] == "edge" and self._edge_state(data["edge"], data["direction"]) != "closed"
        ]
        if not out:
            return None
        return min(out, key=self.edge_capacity_pps)

    def incident_edges(self, zone_id: str) -> list[Edge]:
        """Every passage touching this zone that is still traversable in at
        least one direction."""
        return [e for e in self._incident[zone_id] if e.state != "closed"]

    def configured_counterflow(self, zone_id: str) -> float:
        """Capacity-weighted counterflow ratio over the zone's open passages.

        This is the *configured* half of kappa: counterflow that an operator,
        a marshal report, or a scenario has declared on a specific passage
        (and that a Phase-5 `ONE_WAY` intervention sets back to zero, per PRD
        §7.1). The measured half arrives per-tick on Observations; the risk
        engine takes the worse of the two."""
        num = den = 0.0
        for edge in self.incident_edges(zone_id):
            cap = self.edge_capacity_pps(edge)
            num += edge.counterflow_ratio * cap
            den += cap
        return num / den if den else 0.0

    def counterflow_map(self) -> dict[str, float]:
        """`configured_counterflow` for every zone at once. Edge configuration
        is fixed for the whole of a forecast projection and for the whole of a
        live tick, so callers resolve it once instead of per zone per step."""
        return {zid: self.configured_counterflow(zid) for zid in self.zones}

    def rho_crit(self) -> float:
        """Density (p/m^2) at which nominal_capacity was set — Orange onset.
        Kept as one constant here rather than re-deriving it per zone, since
        every zone in gen_twin.py uses the same 4 p/m^2 basis."""
        return 4.0

    def jam_capacity_persons(self, zone_id: str) -> float:
        """Absolute physical ceiling — no more people fit, regardless of
        risk level. ~8 p/m^2 is standard crush-jam density in pedestrian
        literature (above the CRS "critical" onset of ~6 p/m^2 in PRD §6.4,
        which is a risk threshold, not a physical limit)."""
        return self.zones[zone_id].area_m2 * 8.0

    # -- Local metric frame (for velocity vectors, PRD §5.1 "venue frame") --

    def to_local_m(self, lon: float, lat: float) -> tuple[float, float]:
        """Inverse of scripts/gen_twin.py's projection — recovers local ENU
        metres from lon/lat using the twin's own stored origin, so this is
        never a second, driftable copy of the projection constants."""
        x = (lon - self.venue.origin_lon) * self._m_per_deg_lon
        y = (lat - self.venue.origin_lat) * M_PER_DEG_LAT
        return x, y

    def zone_centroid_m(self, zone_id: str) -> tuple[float, float]:
        """Centroid of a zone's polygon in local ENU metres (cached)."""
        if zone_id not in self._centroid_cache:
            ring = self.zones[zone_id].polygon[:-1]  # drop the closing repeat
            pts = [self.to_local_m(lon, lat) for lon, lat in ring]
            cx = sum(p[0] for p in pts) / len(pts)
            cy = sum(p[1] for p in pts) / len(pts)
            self._centroid_cache[zone_id] = (cx, cy)
        return self._centroid_cache[zone_id]

    def summary(self) -> str:
        return (
            f"{self.venue.name} — {len(self.zones)} zones, "
            f"{len(self.edges)} edges, {len(self.gates)} gates "
            f"({sum(1 for g in self.gates.values() if g.kind == 'entry')} entry, "
            f"{sum(1 for g in self.gates.values() if g.kind == 'exit')} exit)"
        )
