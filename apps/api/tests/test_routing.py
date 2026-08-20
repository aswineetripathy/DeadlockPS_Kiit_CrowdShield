"""Risk-weighted safe routing (PRD §4.4, §11.2) — `app/routing.py`.

The claim under test is not "A* returns a path". It is that the path is the
*safest available* one: that risk actually changes the answer, that a closed
passage is never proposed, and that the search is provably optimal rather
than merely plausible.
"""

from __future__ import annotations

import networkx as nx
import pytest

from app.config import Config
from app.routing import NoRoute, _legs, safe_route
from app.schemas import ZoneState
from app.twin import OUTSIDE, Twin
from tests.conftest import SCENARIO_PATH, TWIN_PATH, build_pipeline


def zone_states(twin: Twin, crs: dict[str, float] | None = None, occupancy: int = 0) -> dict[str, ZoneState]:
    """A flat, quiet venue with named exceptions — so a test's risk field is
    exactly what it says it is and nothing else."""
    crs = crs or {}
    return {
        zid: ZoneState(zone_id=zid, crs=crs.get(zid, 0.0), occupancy=occupancy)
        for zid in twin.zone_ids()
    }


def open_east_relief(twin: Twin) -> None:
    """Put the venue in the state an approved `OPEN_EMERGENCY_EXIT(E3)` leaves
    it in, which is the only configuration in which a visitor in the Courtyard
    has two ways out to choose between."""
    twin.gates["E3"].state = "open"
    twin.edges["Z05->Z14"].state = "open"


def blocked_east_relief(twin: Twin) -> dict[str, ZoneState]:
    """The Assembly Ground exit open, dangerous, and backed up.

    Out of the Courtyard there are two ways to the outside: 30 m through the
    Assembly Ground to E3, or 160 m back down the East Corridor to Gate 4.
    Loading the near one is the configuration in which "safest" and
    "shortest" can actually disagree.
    """
    open_east_relief(twin)
    states = zone_states(twin, {"Z14": 95.0})
    states["Z14"] = ZoneState(zone_id="Z14", crs=95.0, occupancy=3_000)
    return states


def test_risk_alone_changes_the_route_over_identical_geometry(twin):
    """The thesis of §4.4 with distance held exactly constant. The Security
    Check has three 40 m ways out — north, south, and on toward Gate 4 — so
    nothing but the risk field can decide between them."""
    twin.gates["E1"].state = "open"
    twin.gates["E2"].state = "open"
    cfg = Config.load()

    avoid_north = safe_route(twin, zone_states(twin, {"Z01": 90.0, "Z04": 90.0}), "Z03", "EXIT", cfg)
    avoid_south = safe_route(twin, zone_states(twin, {"Z02": 90.0, "Z04": 90.0}), "Z03", "EXIT", cfg)

    assert avoid_north.safest.zones == ["Z03", "Z02", OUTSIDE]
    assert avoid_south.safest.zones == ["Z03", "Z01", OUTSIDE]
    # Distance did not vary — only risk did.
    assert avoid_north.safest.total_length_m == avoid_south.safest.total_length_m


def test_the_risk_multiplier_alone_will_not_justify_an_unbounded_detour(twin):
    """A property of PRD §4.4's formula worth knowing before someone reads a
    route as a bug: the risk term is a bounded multiplier, `1 + alpha`, so at
    alpha=3 no zone can ever cost more than 4x its own walking time. A route
    five times longer stays worse however dangerous the short one looks. What
    does overturn that is the *additive* queue term — which is the right shape,
    because a 20-minute wait at a gate really is 20 minutes."""
    open_east_relief(twin)
    cfg = Config.load()
    route = safe_route(twin, zone_states(twin, {"Z14": 95.0}), "Z06", "EXIT", cfg)
    assert route.safest.zones == ["Z06", "Z14", OUTSIDE]
    assert not route.differs


def test_the_safest_route_is_reported_against_the_shortest_one(twin):
    """PRD §4.4's point is a comparison — "the app routes a visitor away from
    the 200 m exit and toward the 400 m exit". A response that only carried
    the chosen route would make that unfalsifiable."""
    route = safe_route(twin, blocked_east_relief(twin), "Z06", "EXIT", Config.load())

    assert route.differs
    assert route.safest.total_length_m > route.shortest.total_length_m
    assert route.safest.peak_crs < route.shortest.peak_crs
    assert "Z14" in route.shortest.zones and "Z14" not in route.safest.zones


def test_the_reason_names_the_zone_the_route_declined(twin):
    """PRD §10.1: the visitor is told *why* ("avoiding East Corridor —
    congested"), not just where to walk."""
    route = safe_route(twin, blocked_east_relief(twin), "Z06", "EXIT", Config.load())
    assert twin.zone("Z14").name in route.reason


def test_reason_says_so_when_the_shortest_route_is_already_safe(twin):
    open_east_relief(twin)
    route = safe_route(twin, zone_states(twin), "Z06", "EXIT", Config.load())
    assert not route.differs
    assert route.reason == "Shortest route is already the safest — nothing on it is congested."


def test_a_route_with_nothing_better_available_still_names_its_worst_zone(twin):
    """"Already the safest" must not read as "safe". When the only way out
    runs through an amber zone, saying so is the difference between a route
    a visitor can judge and one they have to trust."""
    open_east_relief(twin)
    route = safe_route(twin, zone_states(twin, {"Z14": 46.0}), "Z06", "EXIT", Config.load())
    assert not route.differs
    assert twin.zone("Z14").name in route.reason and "46" in route.reason


def test_free_flow_time_lower_bounds_every_legs_risk_weighted_cost(twin):
    """The admissibility property the A* heuristic rests on. If a single leg
    could cost less than its free-flow walking time, the heuristic would
    overestimate and A* could return a route that merely looks good."""
    cfg = Config.load()
    states = zone_states(twin, {"Z05": 88.0, "Z04": 40.0}, occupancy=900)
    for leg in _legs(twin, states, cfg).values():
        assert leg.cost_seconds >= leg.walk_seconds - 1e-9, leg


def test_astar_returns_the_same_optimum_as_an_exhaustive_search(twin):
    """A* with an admissible, consistent heuristic must agree with Dijkstra,
    which explores everything. Checked against an independently built graph
    rather than against the router's own internals."""
    open_east_relief(twin)
    cfg = Config.load()
    states = zone_states(twin, {"Z05": 70.0, "Z14": 20.0}, occupancy=400)
    legs = _legs(twin, states, cfg)

    graph = nx.DiGraph()
    for (u, v), leg in legs.items():
        graph.add_edge(u, v, cost=leg.cost_seconds)

    for source in ("Z06", "Z07", "Z09", "Z08"):
        route = safe_route(twin, states, source, "EXIT", cfg)
        optimal = nx.shortest_path_length(graph, source, OUTSIDE, weight="cost")
        assert route.safest.cost_seconds == pytest.approx(optimal, abs=0.05)


def test_a_closed_passage_is_never_routed_through(twin):
    """Z05->Z06 is the barricade the scenario collapses. A route that used it
    would be sending people into a wall."""
    twin.edges["Z05->Z06"].state = "closed"
    open_east_relief(twin)
    route = safe_route(twin, zone_states(twin), "Z06", "EXIT", Config.load())
    assert all(leg.via != "Z05->Z06" for leg in route.safest.legs)


def test_a_one_way_passage_is_only_routed_through_in_its_open_direction(twin):
    twin.edges["Z04->Z05"].state = "one_way_fwd"  # Z04 -> Z05 only
    with pytest.raises(NoRoute):
        safe_route(twin, zone_states(twin), "Z05", "Z04", Config.load())
    # ...and the reverse trip is still fine.
    assert safe_route(twin, zone_states(twin), "Z04", "Z05", Config.load()).safest.zones == ["Z04", "Z05"]


def test_routing_to_exit_ends_outside_the_venue(twin):
    route = safe_route(twin, zone_states(twin), "Z07", "EXIT", Config.load())
    assert route.safest.zones[-1] == OUTSIDE
    assert route.safest.legs[-1].kind == "gate"


def test_a_route_never_leaves_and_re_enters_the_venue(twin):
    """`OUTSIDE` is one node shared by every gate, so an unconstrained search
    would propose walking out of Gate 4 and back in at the West Lawn entry as
    a shortcut across the site. With the West Lawn passage shut, that
    non-route is the *only* connection between the two zones — so refusing it
    has to mean refusing the trip."""
    twin.gates["G5"].state = "open"  # West Lawn entry, normally shut
    assert twin.edges["Z04->Z10"].state == "closed"
    with pytest.raises(NoRoute):
        safe_route(twin, zone_states(twin), "Z04", "Z10", Config.load())

    # Open the passage and the internal route appears, still without OUTSIDE.
    twin.edges["Z04->Z10"].state = "open"
    route = safe_route(twin, zone_states(twin), "Z04", "Z10", Config.load())
    assert route.safest.zones == ["Z04", "Z10"]


def test_no_route_when_every_exit_is_closed(twin):
    for gate in twin.gates.values():
        gate.state = "closed"
    with pytest.raises(NoRoute):
        safe_route(twin, zone_states(twin), "Z07", "EXIT", Config.load())


def test_a_gate_backlog_pushes_the_route_elsewhere(twin):
    """The gamma term, and the one that can actually overturn a long detour:
    the near exit is 30 m away, and the router still sends you the 160 m way
    round once 3,000 people are queued at it."""
    states = blocked_east_relief(twin)
    cfg = Config.load()

    route = safe_route(twin, states, "Z06", "EXIT", cfg)
    assert route.safest.zones == ["Z06", "Z05", "Z04", OUTSIDE]

    # Drain the queue and the near exit wins again — nothing else changed.
    states["Z14"] = ZoneState(zone_id="Z14", crs=95.0, occupancy=0)
    assert safe_route(twin, states, "Z06", "EXIT", cfg).safest.zones == ["Z06", "Z14", OUTSIDE]


def test_safe_route_runs_against_the_live_scenario():
    """An integration check that the router works off real fused state, not
    just hand-built dictionaries."""
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    for _ in range(400):
        pipeline.process_tick(engine.step())
    route = safe_route(pipeline.twin, pipeline.store.latest, "Z07", "EXIT", pipeline.cfg)
    assert route.safest.zones[0] == "Z07"
    assert route.safest.zones[-1] == OUTSIDE
    assert route.safest.total_seconds > 0


def test_twin_fixture_is_independent_per_test():
    """These tests reconfigure the venue in place; a shared twin would make
    them order-dependent."""
    assert Twin.load(TWIN_PATH).gates["E3"].state == "closed"
