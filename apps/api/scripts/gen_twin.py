"""
Generates data/venue/mela-ground.twin.json.

Zones are authored as rectangles in local ENU meters (x=east, y=north) around
a fixed origin, then projected to lon/lat with an equirectangular approximation
(fine at this scale — the venue spans a few hundred metres). This avoids
hand-computed lat/lng arithmetic, which is where a venue file like this
usually picks up silent mistakes.

Layout narrative (PRD §4.1, §4.2): general public flows
  Parking -> Approach -> Security -> Approach(inner) -> EAST CORRIDOR
  -> Courtyard -> Sanctum Queue -> Sanctum -> Prasad Counter -> back via
  the same corridor. The East Corridor (Z05) is a deliberate cut-vertex:
  it is the *only* passage between the outer venue and the inner courtyard/
  sanctum complex, which is what makes closing Z05->Z06 in the scripted
  scenario an actual trap rather than a cosmetic event. West Lawn (Z10) is
  a second, normally-gated route that the DIVERT intervention opens.
"""

import json
import math
from pathlib import Path

import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from app.schemas import Edge, Gate, TwinVenue, Zone  # noqa: E402

ORIGIN_LON = 85.8412
ORIGIN_LAT = 20.2961
M_PER_DEG_LAT = 111_320.0
M_PER_DEG_LON = 111_320.0 * math.cos(math.radians(ORIGIN_LAT))


def project(x_m: float, y_m: float) -> tuple[float, float]:
    lon = ORIGIN_LON + x_m / M_PER_DEG_LON
    lat = ORIGIN_LAT + y_m / M_PER_DEG_LAT
    return round(lon, 7), round(lat, 7)


def rect_polygon(xmin: float, xmax: float, ymin: float, ymax: float) -> list[tuple[float, float]]:
    corners = [(xmin, ymin), (xmax, ymin), (xmax, ymax), (xmin, ymax), (xmin, ymin)]
    return [project(x, y) for x, y in corners]


def rect_area(xmin: float, xmax: float, ymin: float, ymax: float) -> float:
    return (xmax - xmin) * (ymax - ymin)


# ---------------------------------------------------------------------------
# Zones — (id, name, type, rect[xmin,xmax,ymin,ymax], sensors)
# ---------------------------------------------------------------------------

MESH = ["mesh"]
ZONE_DEFS = [
    ("Z01", "North Approach", "plaza", (-140, -40, -40, 0), MESH),
    ("Z02", "South Approach", "plaza", (40, 140, -40, 0), MESH),
    ("Z03", "Security Check", "queue", (-90, 90, 0, 40), MESH),
    ("Z04", "Inner Approach", "plaza", (-110, 110, 40, 90), MESH),
    ("Z05", "East Corridor", "corridor", (-3, 3, 90, 210), MESH + ["cam-east-corridor"]),
    ("Z06", "Courtyard", "plaza", (-110, 110, 210, 290), MESH),
    ("Z07", "Sanctum Queue", "queue", (-60, 60, 290, 350), MESH),
    ("Z08", "Sanctum", "facility", (-40, 40, 350, 390), MESH),
    ("Z09", "Prasad Counter", "facility", (65, 125, 320, 360), MESH),
    ("Z10", "West Lawn", "plaza", (-280, -160, 100, 220), MESH),
    ("Z11", "Parking North", "facility", (-260, -160, -60, -10), MESH),
    ("Z12", "Parking South", "facility", (160, 260, -60, -10), MESH),
    ("Z13", "Medical / First-Aid", "facility", (115, 155, 210, 250), MESH),
    ("Z14", "Assembly / Overflow Ground", "plaza", (-160, -110, 242, 290), MESH),
]

zones = [
    Zone(
        id=zid,
        name=name,
        type=ztype,
        area_m2=rect_area(*rect),
        nominal_capacity=round(rect_area(*rect) * 4),  # headcount at Orange onset (rho_crit=4 p/m^2)
        polygon=rect_polygon(*rect),
        sensors=sensors,
    )
    for zid, name, ztype, rect, sensors in ZONE_DEFS
]

# Sanity: no two zone rectangles may overlap.
def _overlaps(a, b) -> bool:
    axmin, axmax, aymin, aymax = a
    bxmin, bxmax, bymin, bymax = b
    return axmin < bxmax and bxmin < axmax and aymin < bymax and bymin < aymax


rects = {zid: rect for zid, _, _, rect, _ in ZONE_DEFS}
for i, a in enumerate(ZONE_DEFS):
    for b in ZONE_DEFS[i + 1 :]:
        if _overlaps(rects[a[0]], rects[b[0]]):
            raise SystemExit(f"Zone rectangles overlap: {a[0]} and {b[0]}")

# ---------------------------------------------------------------------------
# Edges — internal zone-to-zone passages only. Boundary connections are Gates.
# specific_flow defaults to 1.3 p/m/s (standard pedestrian planning value);
# Z07->Z08 is throttled to 0.6 to reflect controlled darshan pace.
# ---------------------------------------------------------------------------

EDGE_DEFS = [
    # id, from, to, width_m, length_m, bidirectional, specific_flow, state
    ("Z11->Z01", "Z11", "Z01", 15.0, 40.0, True, 1.3, "open"),
    ("Z12->Z02", "Z12", "Z02", 15.0, 40.0, True, 1.3, "open"),
    ("Z01->Z03", "Z01", "Z03", 20.0, 40.0, True, 1.3, "open"),
    ("Z02->Z03", "Z02", "Z03", 20.0, 40.0, True, 1.3, "open"),
    ("Z03->Z04", "Z03", "Z04", 30.0, 40.0, True, 1.3, "open"),
    # The designed bottleneck: only passage between the outer venue and the
    # inner courtyard/sanctum complex. area = 6 x 120 = 720 m^2 (PRD §4.2 example).
    ("Z04->Z05", "Z04", "Z05", 6.0, 120.0, True, 1.3, "open"),
    # Diversion route — closed by default; the DIVERT intervention opens it.
    ("Z04->Z10", "Z04", "Z10", 10.0, 150.0, True, 1.3, "closed"),
    # The scripted scenario closes this edge at t=21min ("barricade collapse"),
    # trapping inflow in Z05 with nowhere to go — the crush trigger.
    ("Z05->Z06", "Z05", "Z06", 8.0, 40.0, True, 1.3, "open"),
    # Emergency relief link for the corridor itself — opened by "Open Exit E3".
    ("Z05->Z14", "Z05", "Z14", 5.0, 20.0, True, 1.3, "closed"),
    ("Z06->Z13", "Z06", "Z13", 4.0, 30.0, True, 1.3, "open"),
    ("Z06->Z14", "Z06", "Z14", 6.0, 30.0, True, 1.3, "open"),
    ("Z06->Z07", "Z06", "Z07", 15.0, 40.0, True, 1.3, "open"),
    ("Z07->Z08", "Z07", "Z08", 10.0, 30.0, True, 0.6, "open"),
    ("Z08->Z09", "Z08", "Z09", 8.0, 25.0, True, 1.3, "open"),
    ("Z09->Z06", "Z09", "Z06", 8.0, 45.0, True, 1.3, "open"),
]

edges = [
    Edge(
        id=eid,
        **{"from": f, "to": t},
        width_m=w,
        length_m=length,
        bidirectional=bidir,
        specific_flow=sf,
        state=state,
    )
    for eid, f, t, w, length, bidir, sf, state in EDGE_DEFS
]

# Every edge endpoint must reference a real zone.
zone_ids = {z.id for z in zones}
for e in edges:
    if e.from_zone not in zone_ids or e.to_zone not in zone_ids:
        raise SystemExit(f"Edge {e.id} references an unknown zone")

# ---------------------------------------------------------------------------
# Gates — boundary connectors (outside <-> zone). G1-G6 entries/relief,
# E1-E4 emergency-openable exits (PRD §4.1). max_throughput_pps for G3 is
# set above the scenario's peak injection rate (22 pps) so the East
# Corridor's edge capacity (6m x 1.3 = 7.8 pps), not the gate, is the
# intended bottleneck.
# ---------------------------------------------------------------------------

GATE_DEFS = [
    # id, name, zone, kind, emergency, state, max_throughput_pps
    ("G1", "Main Entry North", "Z11", "entry", False, "open", 10.0),
    ("G2", "Main Entry South", "Z12", "entry", False, "open", 10.0),
    ("G3", "Bus Convoy Entry", "Z04", "entry", False, "open", 25.0),
    ("G4", "Outbound Relief Gate", "Z04", "exit", False, "open", 10.0),
    ("G5", "West Lawn Entry", "Z10", "entry", False, "closed", 8.0),
    ("G6", "Service / Marshal Gate", "Z06", "exit", False, "closed", 4.0),
    ("E1", "Emergency Exit — North Approach", "Z01", "exit", True, "closed", 12.0),
    ("E2", "Emergency Exit — South Approach", "Z02", "exit", True, "closed", 12.0),
    ("E3", "Emergency Exit — East Corridor Relief", "Z14", "exit", True, "closed", 15.0),
    ("E4", "Emergency Exit — West Lawn", "Z10", "exit", True, "closed", 10.0),
]

gates = [
    Gate(
        id=gid,
        name=name,
        zone_id=zone,
        kind=kind,
        emergency=emergency,
        state=state,
        max_throughput_pps=cap,
    )
    for gid, name, zone, kind, emergency, state, cap in GATE_DEFS
]

for g in gates:
    if g.zone_id not in zone_ids:
        raise SystemExit(f"Gate {g.id} references an unknown zone")

twin = TwinVenue(
    venue_id="mela-ground",
    name="Mela Ground, Shakti Temple Complex",
    crs="EPSG:4326",
    origin_lon=ORIGIN_LON,
    origin_lat=ORIGIN_LAT,
    zones=zones,
    edges=edges,
    gates=gates,
)

out_path = Path(__file__).resolve().parents[2].parent / "data" / "venue" / "mela-ground.twin.json"
out_path.parent.mkdir(parents=True, exist_ok=True)
out_path.write_text(json.dumps(twin.model_dump(by_alias=True), indent=2) + "\n")
print(f"Wrote {out_path} — {len(zones)} zones, {len(edges)} edges, {len(gates)} gates")
