"""
Risk-weighted safe routing (PRD §4.4, §11.2, §10.1).

Safest-route is A* over the twin graph where the cost of a leg is not
distance but **exposure**:

    cost(leg) = length_m / walking_speed
              * (1 + alpha * CRS_downstream / 100)   # avoid dangerous zones
              * (1 + beta  * counterflow_ratio)      # avoid swimming upstream
              + gamma * queue_delay_estimate         # avoid gate backlogs

alpha, beta and gamma live in `config.yaml`. This is why "safest route" is not
"shortest route", which is the point to make on camera: the app routes a
visitor *away* from the 200 m exit and toward the 400 m one, and both the
operator and the visitor can see which zone it declined to send them through.
Every response therefore carries the shortest path alongside the safest one —
a claim about avoidance that does not show what was avoided is not checkable.

**On the heuristic.** The obvious choice — straight-line distance between zone
centroids over walking speed — is *inadmissible* on this twin, and silently
so: the venue's `length_m` is the length of the passage between two zones, not
the separation of their centroids, and on 14 of the 15 passages it is smaller.
An inadmissible heuristic makes A* return a route it merely likes, which is
not a property to ship in something that tells people where to walk during a
crush. The heuristic used instead is the free-flow walking time to the goal,
obtained by one Dijkstra pass over the same graph with the risk terms removed.
Because every multiplier in the cost above is >= 1 and the queue term is >= 0,
free-flow time is a lower bound on risk-weighted cost leg by leg, so the
heuristic is admissible *and* consistent, and the route A* returns is provably
the safest one available. At 15 nodes this is not a speed optimisation and is
not pretending to be; it is what makes the word "safest" mean something.
"""

from __future__ import annotations

import networkx as nx

from app.config import Config
from app.schemas import RouteLeg, RoutePlan, SafeRoute, ZoneState
from app.twin import OUTSIDE, Twin

EXIT_ALIASES = {"EXIT", "OUTSIDE", "exit", "outside"}


class NoRoute(Exception):
    """No passable path exists — every route out is closed."""


def _legs(twin: Twin, zones: dict[str, ZoneState], cfg: Config) -> dict[tuple[str, str], RouteLeg]:
    """Every traversable leg of the venue right now, costed.

    Entry gates (OUTSIDE -> zone) are omitted entirely: a route inside the
    venue never leaves and re-enters, and leaving OUTSIDE as a through-node
    would let A* propose walking out of Gate 4 and back in at the West Lawn
    entry as a shortcut across the site.
    """
    r = cfg.routing
    speed = cfg.twin.walking_speed
    legs: dict[tuple[str, str], RouteLeg] = {}

    for u, v, data in twin.graph.edges(data=True):
        if u == OUTSIDE:
            continue
        occupancy = float(zones[u].occupancy) if u in zones else 0.0
        downstream = zones.get(v)
        crs = downstream.crs if downstream is not None else 0.0

        if data["kind"] == "gate":
            gate = data["gate"]
            if gate.state == "closed":
                continue
            capacity = twin.gate_capacity_pps(gate)
            queue = occupancy / capacity if capacity > 0 else float("inf")
            length = 0.0  # a gate is a throughput constraint, not a distance
            kappa = 0.0
            via, kind = gate.id, "gate"
        else:
            edge = data["edge"]
            if twin._edge_state(edge, data["direction"]) == "closed":
                continue
            capacity = twin.edge_capacity_pps(edge)
            queue = occupancy / capacity if capacity > 0 else float("inf")
            length = edge.length_m
            # The worse of the declared and the measured counterflow, the same
            # rule the risk engine applies to kappa (app/risk.py).
            kappa = max(edge.counterflow_ratio, downstream.counterflow_ratio if downstream else 0.0)
            via, kind = edge.id, "edge"

        walk = length / speed
        cost = walk * (1.0 + r.alpha_risk * crs / 100.0) * (1.0 + r.beta_counterflow * kappa) + r.gamma_queue * queue
        legs[(u, v)] = RouteLeg(
            from_zone=u,
            to_zone=v,
            via=via,
            kind=kind,  # type: ignore[arg-type]
            length_m=length,
            walk_seconds=round(walk, 2),
            cost_seconds=round(cost, 2),
            crs_downstream=round(crs, 2),
            counterflow_ratio=round(kappa, 4),
            queue_delay_seconds=round(queue, 2),
        )
    return legs


def _plan(legs: dict[tuple[str, str], RouteLeg], path: list[str], zones: dict[str, ZoneState]) -> RoutePlan:
    chain = [legs[(a, b)] for a, b in zip(path, path[1:])]
    return RoutePlan(
        zones=path,
        legs=chain,
        total_length_m=round(sum(leg.length_m for leg in chain), 1),
        total_seconds=round(sum(leg.walk_seconds for leg in chain), 1),
        cost_seconds=round(sum(leg.cost_seconds for leg in chain), 1),
        peak_crs=round(max((zones[z].crs for z in path if z in zones), default=0.0), 1),
    )


def _search(legs: dict[tuple[str, str], RouteLeg], source: str, target: str, key) -> list[str]:
    """A* from `source` to `target` minimising `key(leg)`, with the free-flow
    walking time to the goal as the heuristic — see the module docstring for
    why it is that and not straight-line distance."""
    graph = nx.DiGraph()
    graph.add_nodes_from({n for pair in legs for n in pair})
    for (u, v), leg in legs.items():
        graph.add_edge(u, v, cost=key(leg), walk=leg.walk_seconds)
    if source not in graph or target not in graph:
        raise NoRoute(f"No passable route from {source} to {target}")

    try:
        free_flow = nx.single_source_dijkstra_path_length(graph.reverse(copy=False), target, weight="walk")
    except nx.NetworkXError as exc:  # pragma: no cover - target is checked above
        raise NoRoute(str(exc)) from exc

    try:
        return nx.astar_path(
            graph,
            source,
            target,
            heuristic=lambda u, _v: free_flow.get(u, 0.0),
            weight=lambda _u, _v, data: data["cost"],
        )
    except nx.NetworkXNoPath as exc:
        raise NoRoute(f"No passable route from {source} to {target}") from exc


def safe_route(
    twin: Twin,
    zones: dict[str, ZoneState],
    from_zone: str,
    to: str,
    cfg: Config,
) -> SafeRoute:
    """PRD §11.2's `/v1/routes/safe`. `to` is a zone id, or `EXIT` for the
    nearest safe way out — which needs no special case, because every exit
    gate in the twin already converges on the same `OUTSIDE` sink."""
    target = OUTSIDE if to in EXIT_ALIASES else to
    legs = _legs(twin, zones, cfg)

    safest_path = _search(legs, from_zone, target, key=lambda leg: leg.cost_seconds)
    shortest_path = _search(legs, from_zone, target, key=lambda leg: leg.walk_seconds)
    safest = _plan(legs, safest_path, zones)
    shortest = _plan(legs, shortest_path, zones)
    differs = safest_path != shortest_path

    return SafeRoute(
        from_zone=from_zone,
        to=to,
        safest=safest,
        shortest=shortest,
        differs=differs,
        reason=_reason(twin, zones, safest, shortest, differs),
    )


def _reason(
    twin: Twin,
    zones: dict[str, ZoneState],
    safest: RoutePlan,
    shortest: RoutePlan,
    differs: bool,
) -> str:
    """The *why*, in the words PRD §10.1 asks for ("avoiding East Corridor —
    congested"). Assembled from the two paths' difference, so it can only ever
    name a zone the route genuinely declined to use."""
    if not differs:
        if safest.peak_crs < 1.0:
            return "Shortest route is already the safest — nothing on it is congested."
        worst = max((z for z in safest.zones if z in zones), key=lambda z: zones[z].crs)
        return (
            f"Shortest route is already the safest — its worst zone is "
            f"{twin.zone(worst).name} at CRS {zones[worst].crs:.0f}."
        )
    avoided = sorted(
        (z for z in shortest.zones if z not in safest.zones and z in zones),
        key=lambda z: zones[z].crs,
        reverse=True,
    )
    detour = safest.total_length_m - shortest.total_length_m
    if not avoided:
        return f"Re-routed around a gate backlog; {detour:+.0f} m."
    worst = zones[avoided[0]]
    return (
        f"Avoiding {twin.zone(avoided[0]).name} — {worst.level}, CRS {worst.crs:.0f}. "
        f"{detour:+.0f} m for a route whose worst zone is CRS {safest.peak_crs:.0f}."
    )
