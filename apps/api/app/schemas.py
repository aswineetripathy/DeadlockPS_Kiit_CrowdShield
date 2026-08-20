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
from typing import Any, Literal, Optional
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

    `counterflow` and `throughflow` are not in PRD §5.1's literal listing, but
    PRD §6.1's per-zone state vector requires both and marks their source as
    "fused" — i.e. they are supposed to arrive through this contract. Every
    lane can produce them without new sensing: vision from the sign of the
    optical-flow field and a line count, mesh from consecutive-zone transition
    counts, the simulator from its two sub-populations. Both are optional and
    additive, so no existing producer or consumer changes.

    `ephemeral_id` is Phase 3's one addition. It is not a person identifier —
    it is the *aggregation key* the mesh adapter uses to count distinct
    reporters for the k-anonymity gate (PRD §5.5) before a mesh Observation is
    ever published. It never leaves `app/mesh.py`: the k-anon/DP pass consumes
    it and the Observation that comes out the other side does not carry it.
    Vision and the simulator never set it.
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
    counterflow: Optional[float] = None  # kappa, 0-1, share of flow opposing the dominant direction
    throughflow: Optional[float] = None  # Q, persons/s discharged across the zone's boundary

    coverage: float = Field(default=1.0, ge=0.0, le=1.0)  # fraction of zone this source can see
    confidence: float = Field(default=1.0, ge=0.0, le=1.0)  # source self-assessed quality
    ephemeral_id: Optional[str] = None  # pre-aggregation dedupe key only — see docstring


class ObservationBatch(BaseModel):
    """POST /v1/observations body — a lane reports one or more readings at once."""

    model_config = ConfigDict(extra="forbid")

    observations: list[Observation]


# ---------------------------------------------------------------------------
# Lane A — the raw phone-mesh wire payload (PRD §5.2)
# ---------------------------------------------------------------------------
#
# This is deliberately NOT an Observation. It is what a single phone
# transmits every report_interval_seconds, and it is pre-aggregation,
# pre-k-anonymity, pre-differential-privacy — everything §5.5's gate exists to
# sit in front of. It reaches the server, is pooled per zone in app/mesh.py,
# and is discarded the moment that zone's next Observation is published; nothing
# here is retained, logged, or exposed on any read path. `POST /v1/mesh/reports`
# is its only door — not `/v1/observations`, which only ever carries the
# already-anonymised output of that door.

MotionState = Literal["still", "walking", "jostling"]
SpeedBucket = Literal["stationary", "slow", "normal", "fast"]


class MeshReport(BaseModel):
    """One phone's report for one interval. Matches PRD §5.2's on-device
    pipeline output exactly: `{ zone_id, motion_state, speed_bucket,
    ephemeral_id, ts }` — nothing else crosses the privacy boundary."""

    model_config = ConfigDict(extra="forbid")

    zone_id: str
    motion_state: MotionState
    speed_bucket: SpeedBucket
    ephemeral_id: str
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MeshReportBatch(BaseModel):
    """POST /v1/mesh/reports body. A phone may batch reports across its
    poll interval (e.g. after reconnecting), so this is a list, not a
    singleton, exactly like ObservationBatch."""

    model_config = ConfigDict(extra="forbid")

    reports: list[MeshReport]


# ---------------------------------------------------------------------------
# Fused per-zone state (PRD §6.1, §11.5)
# ---------------------------------------------------------------------------

RiskLevel = Literal["green", "amber", "orange", "red", "critical"]


class ZoneState(BaseModel):
    """Fused, per-zone snapshot produced once per tick.

    Kinematic fields (density..occupancy) come from fusion over this tick's
    Observations; `density_roc`, `counterflow_ratio` and `throughflow` are
    completed by the risk engine, which is the only component that has the
    history and the twin geometry they need. Risk fields (pressure..drivers)
    are the risk engine's own output (PRD §6.1-§6.5).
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
    ttc_min: Optional[float] = None  # minutes until predicted to cross Orange; None = not within horizon
    crs_forecast: Optional[float] = None  # peak CRS the twin propagation predicts within the horizon
    drivers: dict[str, float] = Field(default_factory=dict)  # factor decomposition, sums to 1.0

    # Fusion metadata
    confidence: float = Field(default=0.0, ge=0.0, le=1.0)  # zone_confidence
    modalities_agree: bool = False
    sources: list[str] = Field(default_factory=list)  # source_ids contributing this tick


# ---------------------------------------------------------------------------
# Alert (PRD §6.6, §11.5) — raised by app/alerting.py
# ---------------------------------------------------------------------------

AlertState = Literal["open", "acknowledged", "closed"]
AlertBasis = Literal["observed", "forecast"]


class Alert(BaseModel):
    """An open finding about one zone (PRD §6.6).

    An alert can be raised by what the zone *is* (`basis="observed"`) or by
    what the twin propagation says it will *become* inside the forecast
    horizon (`basis="forecast"`). The forecast path is what buys the lead
    time PRD §6.5 promises: by the time a corridor's own measured CRS reaches
    Orange, the warning is worth minutes, not the ten the product claims.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex)
    zone_id: str
    level: RiskLevel  # level of `crs`, i.e. of whichever basis raised the alert
    crs: float  # the score the alert gate fired on: max(observed, forecast peak)
    crs_observed: float = 0.0  # the zone's CRS right now
    crs_forecast: Optional[float] = None  # peak CRS predicted within the horizon
    basis: AlertBasis = "observed"
    ttc_min: Optional[float] = None  # minutes until the zone is predicted to cross Orange
    drivers: dict[str, float] = Field(default_factory=dict)  # factor decomposition, sums to 1.0
    confidence: float = 0.0  # zone_confidence at the time of the last update
    corroborated_by: list[str] = Field(default_factory=list)  # sources that agreed
    opened_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    opened_at_sim_min: Optional[float] = None  # scenario time of opening, for replay analysis
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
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
# WebSocket protocol (PRD §11.4) — only the message types Phase 0/1/2 emit.
# Recommendation/action/incident/broadcast messages are added in the phases
# that produce them (5, 6) rather than stubbed empty here.
# ---------------------------------------------------------------------------


class TickMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["tick"] = "tick"
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    zones: list[ZoneState]


class AlertMessage(BaseModel):
    """PRD §11.4 `{"type": "alert", "alert": {...}}` — emitted when an alert
    opens, when its numbers move enough to matter, and when it closes."""

    model_config = ConfigDict(extra="forbid")

    type: Literal["alert"] = "alert"
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    event: Literal["opened", "updated", "closed"]
    alert: Alert


class SimMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["sim"] = "sim"
    state: Literal["stopped", "running", "paused"]
    t_min: float
    speed: float
    scenario: Optional[str] = None
    duration_min: float = 0.0


# ---------------------------------------------------------------------------
# Zone forecast (PRD §6.5, §9.1 task 4.4) — the twin-propagation trajectory
# behind the zone drill-down's actual-vs-predicted chart. Pulled on demand
# (GET, not pushed over the WS stream) because it only changes once every
# `forecast_refresh_ticks`, not every tick — see app/sim/propagate.py.
# ---------------------------------------------------------------------------


class ForecastPoint(BaseModel):
    model_config = ConfigDict(extra="forbid")

    t_min_ahead: float  # minutes from now, not an absolute sim time
    crs: float
    pressure: float


class ZoneForecastOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zone_id: str
    ttc_min: Optional[float] = None
    peak_crs: float = 0.0
    peak_at_min: float = 0.0
    trajectory: list[ForecastPoint] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Governance — audit ledger (PRD §11.5, §12.1) and citizen/marshal incident
# reports (PRD §10.1, §11.3). AI clustering/normalisation of raw reports
# (PRD §8.3) and the WS push for a new incident are Phase 6 additions, same
# as this file's note above about recommendation/action/broadcast messages —
# not stubbed here ahead of the phase that produces them. What's here is the
# real, durable part: the record itself.
# ---------------------------------------------------------------------------


class AuditEntry(BaseModel):
    """One append-only ledger row. `hash` chains to `prev_hash`, so an
    entry edited or removed after the fact breaks `verify()` from that point
    forward — see app/ledger.py."""

    model_config = ConfigDict(extra="forbid")

    seq: int
    ts: datetime
    actor: str
    event_type: str
    payload: dict[str, Any]
    payload_hash: str
    prev_hash: str
    hash: str


IncidentCategory = Literal["crowd_surge", "medical", "barricade", "lost_person", "other"]
IncidentSeverity = Literal["info", "advisory", "urgent"]
IncidentStatus = Literal["new", "acknowledged", "resolved"]
ReporterRole = Literal["citizen", "marshal"]


class IncidentCreate(BaseModel):
    """`POST /v1/incidents` body (PRD §10.1's Report screen: category grid,
    optional free text, auto zone-tagged by the client — never a raw
    coordinate, same rule as `Observation`). Category is self-selected by the
    reporter here; inferring it from free text is Phase 6's AI layer."""

    model_config = ConfigDict(extra="forbid")

    zone_id: str
    category: IncidentCategory
    reported_by_role: ReporterRole = "citizen"
    raw_text: str = ""
    lang: str = "en"


class Incident(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex)
    zone_id: str
    category: IncidentCategory
    severity: IncidentSeverity = "advisory"
    reported_by_role: ReporterRole = "citizen"
    raw_text: str = ""
    lang: str = "en"
    cluster_id: Optional[str] = None  # Phase 6: AI-clustered dedup key; unset until then
    corroboration_count: int = 1
    status: IncidentStatus = "new"
    reported_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class IncidentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: IncidentStatus
