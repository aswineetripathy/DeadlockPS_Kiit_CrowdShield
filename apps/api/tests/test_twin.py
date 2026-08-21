import networkx as nx

from app.twin import OUTSIDE
from tests.conftest import TWIN_PATH


def test_loads_14_zones_15_edges_10_gates(twin):
    assert len(twin.zones) == 14
    assert len(twin.edges) == 15
    assert len(twin.gates) == 10


def test_graph_is_weakly_connected(twin):
    assert nx.is_weakly_connected(twin.graph)


def test_z05_matches_prd_worked_example(twin):
    z05 = twin.zone("Z05")
    assert z05.area_m2 == 720
    assert z05.nominal_capacity == 2880
    edge = twin.edge_between("Z04", "Z05")
    assert edge.width_m == 6.0
    assert edge.length_m == 120


def test_z05_is_the_only_route_into_the_inner_complex(twin):
    """Removing Z05 must disconnect the outer venue from the sanctum complex —
    this is the load-bearing assumption behind the scripted barricade-collapse
    scenario (closing Z05->Z06 must actually trap people)."""
    g2 = twin.graph.copy()
    g2.remove_node("Z05")
    assert not nx.has_path(g2, "Z04", "Z08")


def test_gate_capacity_respects_state(twin):
    assert twin.gate_capacity_pps(twin.gates["G3"]) == 25.0
    assert twin.gate_capacity_pps(twin.gates["G5"]) == 0.0  # closed by default


def test_closed_edge_blocks_both_directions(twin):
    twin.edges["Z05->Z06"].state = "closed"
    assert "Z06" not in twin.neighbors_out("Z05")
    assert "Z05" not in twin.neighbors_out("Z06")


def test_zone_centroid_round_trips_local_projection(twin):
    x, y = twin.zone_centroid_m("Z05")
    assert abs(x) < 1.0  # Z05 is centred on the origin's x by construction
    assert 149 < y < 151  # spans y=90..210 in gen_twin.py, centroid at 150


def test_every_zone_polygon_is_a_closed_axis_aligned_rectangle(twin):
    """The Companion draws the venue as a plan — one positioned view per zone,
    no map library, no tiles — which is what makes PRD §10.3's airplane-mode
    map true by construction (`apps/mobile/components/venue-map.tsx`). That
    renderer draws each zone as its bounding box, which is *exact* only while
    every zone is a rectangle. `gen_twin.py` authors them that way; this is the
    assertion that keeps it true, because the failure mode otherwise is a phone
    silently drawing a shape the venue does not have.
    """
    for zone in twin.zones.values():
        ring = zone.polygon
        assert ring[0] == ring[-1], f"{zone.id}: polygon ring is not closed"
        corners = ring[:-1]
        assert len(corners) == 4, f"{zone.id}: {len(corners)} corners, not 4"
        assert len({lon for lon, _ in corners}) == 2, f"{zone.id}: not axis-aligned in lon"
        assert len({lat for _, lat in corners}) == 2, f"{zone.id}: not axis-aligned in lat"
