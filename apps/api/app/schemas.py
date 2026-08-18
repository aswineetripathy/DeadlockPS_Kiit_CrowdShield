"""
CrowdShield frozen data contracts.

These are the schemas every module talks through. Observation is the single
door all sensing lanes (phone mesh, vision, simulator, manual reports) use to
enter the system — see PRD §5.1. ZoneState is the fused, per-zone snapshot
produced every tick. Changing a field here cascades through fusion, risk,
alerting, the twin, and both frontends — treat this file as frozen.

Field naming uses ASCII identifiers for the Greek symbols in the PRD's risk
maths (PRD §6.1), documented per-field below.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal, Optional
from uuid import uuid4

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Sensing — the universal Observation contract (PRD §5.1)
# ---------------------------------------------------------------------------

Modality = Literal["mesh", "vision", "sim", "manual"]


class Observation(BaseModel):
    """One sensor's reading of one zone at one instant.

    No field on this model can identify a person: no device IDs, no raw
    coordinates, no imagery. That is enforced here, not by policy elsewhere —
    see PRD §5.1 and §12.1.
    """

    model_config = ConfigDict(extra="forbid")

    obs_id: str = Field(default_factory=lambda: uuid4().hex)
    zone_id: str
    source_id: str  # e.g. "mesh", "cam-east-corridor", "sim"
    modality: Modality
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # Any subset may be present; fusion (Phase 3) handles missing fields.
    count: Optional[int] = None  # persons observed in zone
    density: Optional[float] = None  # persons / m^2
    velocity: Optional[tuple[float, float]] = None  # mean (vx, vy) m/s, venue frame
    speed_var: Optional[float] = None  # sigma^2_v, (m/s)^2 — turbulence proxy
    divergence: Optional[float] = None  # grad.v, s^-1 (negative = compressing)
    motion_mix: Optional[dict[str, float]] = None  # {"still":.4,"walking":.5,"jostling":.1}

    coverage: float = Field(default=1.0, ge=0.0, le=1.0)  # fraction of zone this source can see
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)  # source self-assessed quality


class ObservationBatch(BaseModel):
    """POST /v1/observations body — a lane reports one or more readings at once."""

    model_config = ConfigDict(extra="forbid")

    observations: list[Observation]


# ---------------------------------------------------------------------------
# Fused per-zone state (PRD §6.1, §11.5)
# ---------------------------------------------------------------------------

RiskLevel = Literal["green", "amber", "orange", "red", "critical"]


class ZoneState(BaseModel):
    """Fused, per-zone snapshot produced once per tick.

    Kinematic fields (density..throughflow) are populated by fusion (Phase 3).
    Risk fields (pressure..drivers) are populated by the risk engine (Phase 2)
    and default to an "unscored" state until then — Phase 1 emits ZoneState
    with risk fields left at their defaults, which is expected.
    """

    model_config = ConfigDict(extra="forbid")

    zone_id: str
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

    # Kinematics — fused across sources
    density: float = 0.0  # rho, persons/m^2
    density_roc: float = 0.0  # rho-dot, persons/m^2/min
    velocity: tuple[float, float] = (0.0, 0.0)  # v-bar, m/s
    speed_var: float = 0.0  # sigma^2_v, (m/s)^2
    divergence: float = 0.0  # grad.v, s^-1 (negative = compressing)
    counterflow_ratio: float = 0.0  # kappa, 0-1
    jostle_fraction: float = 0.0  # J, 0-1, from mesh motion_mix
    throughflow: float = 0.0  # Q, persons/s across the controlling edge
    occupancy: int = 0  # headcount estimate for this zone

    # Risk (Phase 2)
    pressure: float = 0.0  # P = rho * sigma^2_v, s^-2
    crs: float = 0.0  # Crush Risk Score, 0-100
    level: RiskLevel = "green"
    ttc_min: Optional[float] = None  # time-to-critical, minutes
    drivers: dict[str, float] = Field(default_factory=dict)  # factor decomposition, sums to 1.0

    # Fusion metadata
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)  # zone_confidence
    modalities_agree: bool = False
    sources: list[str] = Field(default_factory=list)  # source_ids contributing this tick


# ---------------------------------------------------------------------------
# Alert (PRD §6.6, §11.5) — shape frozen now; alerting logic lands in Phase 2
# ---------------------------------------------------------------------------

AlertState = Literal["open", "acknowledged", "closed"]


class Alert(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex)
    zone_id: str
    level: RiskLevel
    crs: float
    ttc_min: Optional[float] = None
    drivers: dict[str, float] = Field(default_factory=dict)
    corroborated_by: list[str] = Field(default_factory=list)  # modalities that agreed
    opened_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    closed_at: Optional[datetime] = None
    state: AlertState = "open"


# ---------------------------------------------------------------------------
# Digital twin — venue graph (PRD §4.2)
# ---------------------------------------------------------------------------

ZoneType = Literal["corridor", "plaza", "queue", "gate", "exit", "facility"]
EdgeState = Literal["open", "one_way_fwd", "one_way_rev", "closed"]
GateKind = Literal["entry", "exit"]
GateState = Literal["open", "closed", "metered"]


class Zone(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    type: ZoneType
    area_m2: float = Field(gt=0)
    nominal_capacity: int = Field(gt=0)  # headcount at rho_crit onset (Orange), area * 4
    polygon: list[tuple[float, float]]  # [lon, lat] ring, matches venue CRS
    sensors: list[str] = Field(default_factory=list)  # modalities/source_ids with coverage here


class Edge(BaseModel):
    """A passage between two zones. Field names mirror the PRD JSON example
    ("from"/"to") via alias; use from_zone/to_zone in Python code."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)

    id: str
    from_zone: str = Field(alias="from")
    to_zone: str = Field(alias="to")
    width_m: float = Field(gt=0)
    length_m: float = Field(gt=0)
    bidirectional: bool = True
    specific_flow: float = Field(default=1.3, gt=0)  # persons / m / s, capacity basis
    state: EdgeState = "open"
    # Set by intervention engine (Phase 5) when metering flow on this edge.
    counterflow_ratio: float = Field(default=0.0, ge=0.0, le=1.0)


class Gate(BaseModel):
    """A controllable throughput node at a zone boundary. Entry gates (G1-G6)
    and emergency exits (E1-E4) share this shape — both are controllable,
    open/closed, throughput-capped boundary nodes (PRD §4.1); `kind` and
    `emergency` distinguish them."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str
    zone_id: str  # the zone this gate opens onto
    kind: GateKind
    emergency: bool = False
    state: GateState = "open"
    max_throughput_pps: float = Field(gt=0)  # persons/s at fully open
    metered_rate_pps: Optional[float] = None  # active only when state == "metered"


class TwinVenue(BaseModel):
    model_config = ConfigDict(extra="forbid")

    venue_id: str
    name: str
    crs: str = "EPSG:4326"
    # Projection origin the polygons were generated from (equirectangular,
    # metres-per-degree at this latitude) — lets any consumer recover a local
    # ENU metre frame from the lon/lat polygons without a second source of
    # truth for the projection constants (see scripts/gen_twin.py).
    origin_lon: float
    origin_lat: float
    zones: list[Zone]
    edges: list[Edge]
    gates: list[Gate]


# ---------------------------------------------------------------------------
# Simulator — scenario contract (PRD §5.4)
# ---------------------------------------------------------------------------

EventType = Literal["edge_state", "gate_state", "counterflow"]


class ArrivalStep(BaseModel):
    model_config = ConfigDict(extra="forbid")

    t_min: float = Field(ge=0)
    gate: str
    rate_pps: float = Field(ge=0)


class ScenarioEvent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    t_min: float = Field(ge=0)
    type: EventType
    reason: Optional[str] = None
    # edge_state / gate_state
    edge: Optional[str] = None
    gate: Optional[str] = None
    state: Optional[str] = None
    # counterflow
    ratio: Optional[float] = Field(default=None, ge=0.0, le=1.0)


class Scenario(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str
    duration_min: float = Field(gt=0)
    population: int = Field(gt=0)
    arrival_profile: list[ArrivalStep]
    events: list[ScenarioEvent] = Field(default_factory=list)
    expected_outcome: Optional[str] = None


# ---------------------------------------------------------------------------
# WebSocket protocol (PRD §11.4) — only the message types Phase 0/1 emit.
# Alert/recommendation/action/incident/broadcast messages are added in the
# phases that produce them (2, 5, 6) rather than stubbed empty here.
# ---------------------------------------------------------------------------


class TickMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["tick"] = "tick"
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    zones: list[ZoneState]


class SimMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["sim"] = "sim"
    state: Literal["stopped", "running", "paused"]
    t_min: float
    speed: float
    scenario: Optional[str] = None
    duration_min: float = 0.0
