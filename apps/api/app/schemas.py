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
# WebSocket protocol (PRD §11.4). The rest of the message types are further
# down, next to the entities they carry.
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
    cluster_id: Optional[str] = None  # "{zone}:{dedup_key}" once normalised (PRD §8.3)
    corroboration_count: int = 1
    status: IncidentStatus = "new"
    # Phase 6 (PRD §8.3). `normalised_by` says whether the model read the
    # report or whether it was grouped by zone and dropdown — the difference
    # between "AI-clustered" and "sorted", and not one to leave implicit.
    summary: str = ""
    entities: list[str] = Field(default_factory=list)
    normalised_by: Optional[Literal["ai", "heuristic"]] = None
    reported_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    reported_at_sim_min: float = 0.0  # scenario time, which is what clustering windows use
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class IncidentPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: IncidentStatus


# ---------------------------------------------------------------------------
# Intervention engine (PRD §7, §11.2, §11.5) — the counterfactual layer.
#
# One deliberate departure from PRD §11.5's entity table, which gives
# `Intervention` a singular `action_type` + `params`: PRD §7.2 requires the
# engine to evaluate *pairs* of actions and §7.3's top recommendation is one
# ("One-way inbound Z04->Z05 + Open Exit E3"), so an intervention has to be
# able to hold a set. Single actions are the one-element case.
# ---------------------------------------------------------------------------


ActionType = Literal[
    "OPEN_GATE",
    "CLOSE_GATE",
    "METER_GATE",
    "ONE_WAY",
    "OPEN_EMERGENCY_EXIT",
    "DIVERT",
    "DEPLOY_MARSHALS",
    "BROADCAST",
]


class InterventionAction(BaseModel):
    """One legal action against the twin's current configuration (PRD §7.1).

    `target` is a gate id, an edge id or a zone id depending on `type` — see
    app/interventions.py, which is the only module that interprets it.
    `label` is the real-world instruction an operator (or a marshal) reads;
    it is generated with the action rather than in the UI so the ledger, the
    dashboard and a marshal's phone all quote the same words.
    """

    model_config = ConfigDict(extra="forbid")

    type: ActionType
    target: str
    params: dict[str, Any] = Field(default_factory=dict)
    label: str = ""
    cost: float = Field(default=0.0, ge=0.0, le=1.0)  # operational cost, config.yaml


class ProjectedOutcome(BaseModel):
    """What one 15-minute projection says will happen (PRD §7.2).

    `peak_pressure` and `peak_exposed` are venue-wide; `peak_pressure_zone`
    and `peak_crs_zone` are for the zone the recommendation is about. Both
    are reported because they answer different questions, and an action that
    improves the second while worsening the first is exactly the failure this
    engine must not recommend — see app/sim/propagate.py's `Projection`.
    """

    model_config = ConfigDict(extra="forbid")

    peak_pressure: float = 0.0  # s^-2, venue-wide
    peak_pressure_zone: float = 0.0  # s^-2, target zone
    peak_crs_zone: float = 0.0
    ttc_min: Optional[float] = None  # target zone's predicted Orange crossing
    peak_exposed: float = 0.0  # people simultaneously in an Orange-or-worse zone
    trajectory: list[ForecastPoint] = Field(default_factory=list)  # target zone's curve


class OutcomeDelta(BaseModel):
    """Predicted change versus doing nothing. Sign convention throughout:
    **negative is better** for pressure and exposure, **positive is better**
    for lead time — the same convention PRD §7.3's card prints."""

    model_config = ConfigDict(extra="forbid")

    peak_pressure_pct: float = 0.0  # % change in venue-wide peak pressure
    peak_pressure_zone_pct: float = 0.0  # % change in the target zone's peak pressure
    ttc_gained_min: float = 0.0  # minutes of lead time bought
    exposed: float = 0.0  # change in peak simultaneous Orange+ headcount


class InterventionOutcome(BaseModel):
    """POST /v1/interventions/simulate response — the counterfactual for an
    arbitrary action set (PRD §11.2)."""

    model_config = ConfigDict(extra="forbid")

    zone_id: str
    actions: list[InterventionAction]
    horizon_min: float
    baseline: ProjectedOutcome
    projected: ProjectedOutcome
    delta: OutcomeDelta
    score: float = 0.0


class Recommendation(BaseModel):
    """One ranked option in the right rail (PRD §7.3)."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex)
    rank: int
    actions: list[InterventionAction]
    score: float
    cost: float
    projected: ProjectedOutcome
    delta: OutcomeDelta
    rationale: str = ""


class RecommendationSet(BaseModel):
    """GET /v1/interventions/recommend response. `baseline` is carried once
    rather than on every option — it is the same projection for all of them,
    and it is a 90-point curve."""

    model_config = ConfigDict(extra="forbid")

    zone_id: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    sim_t_min: float = 0.0
    horizon_min: float = 0.0
    baseline: ProjectedOutcome = Field(default_factory=ProjectedOutcome)
    options: list[Recommendation] = Field(default_factory=list)
    candidates_evaluated: int = 0
    sweep_ms: float = 0.0


class SimulateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zone_id: str
    actions: list[InterventionAction]


class ApplyRequest(BaseModel):
    """POST /v1/interventions/apply body.

    Either quote a `recommendation_id` from the current set, or pass the
    `actions` directly (what the Modify path in PRD §7.3 posts). `approved_by`
    is mandatory and unfalsifiable by the system: **there is no autonomous
    execution path in this codebase**, which is a design position stated in
    PRD §7.3 and §12.1, so every applied intervention carries a named human.
    """

    model_config = ConfigDict(extra="forbid")

    zone_id: str
    recommendation_id: Optional[str] = None
    actions: Optional[list[InterventionAction]] = None
    approved_by: str = Field(min_length=1)
    note: str = ""


class AppliedIntervention(BaseModel):
    """The executed record (PRD §11.5 `Intervention`, §7.4 fan-out).

    `actual` accumulates the target zone's observed curve after approval, on
    the same clock as `predicted.trajectory`, so the dashboard can overlay
    what happened on what was promised — PRD §7.4's closing beat, and the
    input to the after-action report's prediction-accuracy figure.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex)
    zone_id: str
    actions: list[InterventionAction]
    baseline: ProjectedOutcome
    predicted: ProjectedOutcome
    delta: OutcomeDelta
    approved_by: str
    note: str = ""
    approved_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    approved_at_sim_min: float = 0.0
    task_ids: list[str] = Field(default_factory=list)
    broadcast_id: Optional[str] = None
    actual: list[ForecastPoint] = Field(default_factory=list)
    actual_peak_crs: float = 0.0


# ---------------------------------------------------------------------------
# Marshal tasks (PRD §11.2, §10.2) — the dispatch half of §7.4's fan-out.
# ---------------------------------------------------------------------------

TaskUrgency = Literal["routine", "urgent", "immediate"]
TaskStatus = Literal["issued", "accepted", "en_route", "on_site", "complete"]


class Task(BaseModel):
    """One dispatched assignment.

    `marshal_id` is optional, which is the one deviation from PRD §11.5's
    entity table. An approved intervention's fan-out knows the zone and the
    instruction the moment it fires, but not who will carry it out — so the
    task exists immediately, in that zone's queue, and assignment is a
    separate step (`POST /v1/marshals/{id}/tasks`). The alternative was
    inventing marshal identities to address dispatches to, which would make
    the roster look real before Phase 7 builds one.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex)
    marshal_id: Optional[str] = None  # unset = queued for the zone, unassigned
    zone_id: str
    instruction: str
    reason: str = ""
    urgency: TaskUrgency = "urgent"
    status: TaskStatus = "issued"
    intervention_id: Optional[str] = None
    issued_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    completed_at: Optional[datetime] = None


class TaskCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zone_id: str
    instruction: str
    reason: str = ""
    urgency: TaskUrgency = "urgent"


class TaskPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: TaskStatus


# ---------------------------------------------------------------------------
# The marshal's own view (PRD §10.2) — Phase 7's half of the task model.
#
# A marshal is **not** an anonymous participant, and this is the one place in
# the system where that is true. Everywhere else — the phone mesh, incident
# reports, the vision lane — the privacy rule is that no individual is
# identifiable (PRD §12.1). A marshal is on duty, carrying a venue-issued id,
# and "where is everyone" is the entire point of §10.2's Roster: a coverage
# gap you cannot see is a coverage gap you cannot fix. So presence here is
# named, coarse (a zone, never a coordinate — the same boundary the mesh lane
# draws), and lives only as long as the shift, like every other
# rehearsal-scoped record.
# ---------------------------------------------------------------------------


class Marshal(BaseModel):
    """One marshal on the roster, as everyone else sees them."""

    model_config = ConfigDict(extra="forbid")

    id: str
    name: str = ""
    zone_id: Optional[str] = None  # where they last reported in from
    last_seen: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    open_tasks: int = 0


class MarshalCheckIn(BaseModel):
    """`POST /v1/marshals/{id}/presence` — a marshal's phone reporting in.

    Zone-level, like `MeshReport`: the field that could hold a coordinate does
    not exist, so a future change cannot quietly start sending one."""

    model_config = ConfigDict(extra="forbid")

    zone_id: Optional[str] = None
    name: str = ""


class UpstreamSource(BaseModel):
    """One zone's contribution to what is heading toward another."""

    model_config = ConfigDict(extra="forbid")

    zone_id: str
    zone_name: str
    occupancy: int
    level: RiskLevel
    distance_m: float
    eta_min: float


class ZoneBrief(BaseModel):
    """PRD §10.2's Zone Brief: the assigned zone's live state *and upstream
    pressure* — "3,000 people will reach you in 6 minutes".

    The headline is deliberately the arrival, not the current density. A
    marshal standing in a zone can already see how full it is; what they
    cannot see is the wave behind the wall.
    """

    model_config = ConfigDict(extra="forbid")

    zone_id: str
    zone_name: str
    state: ZoneState
    upstream_people: int
    upstream_eta_min: Optional[float] = None  # None when nothing is upstream
    sources: list[UpstreamSource] = Field(default_factory=list)
    headline: str = ""


# ---------------------------------------------------------------------------
# Broadcast (PRD §11.5, §7.4 item 3).
#
# The record is real and complete here; the *content* is not yet. PRD §8.2's
# multilingual generation is Phase 6, so `languages` currently carries the
# single operator-language string the fan-out composed from the approved
# action. Phase 6 replaces that one entry with eight — it does not change
# this shape.
# ---------------------------------------------------------------------------


class Broadcast(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex)
    zone_ids: list[str]
    severity: Literal["info", "advisory", "urgent"] = "advisory"
    languages: dict[str, str] = Field(default_factory=dict)  # lang code -> message
    # PRD §8.2's other two channels. Empty when the broadcast was composed by
    # the deterministic fan-out rather than generated: an SMS variant that is
    # just the announcement truncated is not an SMS variant.
    sms_short: dict[str, str] = Field(default_factory=dict)
    pa_script: dict[str, str] = Field(default_factory=dict)
    approved_by: str
    intervention_id: Optional[str] = None
    sent_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    recipients_est: int = 0


# ---------------------------------------------------------------------------
# Risk-weighted safe routing (PRD §4.4, §11.2, §10.1)
# ---------------------------------------------------------------------------


class RouteLeg(BaseModel):
    model_config = ConfigDict(extra="forbid")

    from_zone: str
    to_zone: str  # a zone id, or "OUTSIDE" for a leg through an exit gate
    via: str  # edge id or gate id
    kind: Literal["edge", "gate"]
    length_m: float
    walk_seconds: float  # free-flow time, length / walking_speed
    cost_seconds: float  # risk-weighted cost — what A* actually minimised
    crs_downstream: float
    counterflow_ratio: float = 0.0
    queue_delay_seconds: float = 0.0


class RoutePlan(BaseModel):
    model_config = ConfigDict(extra="forbid")

    zones: list[str]
    legs: list[RouteLeg]
    total_length_m: float = 0.0
    total_seconds: float = 0.0  # free-flow walking time along this path
    cost_seconds: float = 0.0  # risk-weighted cost of this path
    peak_crs: float = 0.0  # worst zone the route passes through


class SafeRoute(BaseModel):
    """GET /v1/routes/safe response.

    `shortest` is returned alongside `safest` on purpose: "safest route !=
    shortest route" is only a claim until you can see the route it declined
    and why (PRD §4.4, §10.1's "with *why*").
    """

    model_config = ConfigDict(extra="forbid")

    from_zone: str
    to: str
    safest: RoutePlan
    shortest: RoutePlan
    differs: bool = False
    reason: str = ""


# ---------------------------------------------------------------------------
# WebSocket protocol, Phase 5 additions (PRD §11.4)
# ---------------------------------------------------------------------------


class RecommendationMessage(BaseModel):
    """PRD §11.4's `{"type": "recommendation", "zone_id", "options"}`, plus the
    sweep metadata the cards display.

    Carrying the whole set rather than just the options is what stops a
    connected dashboard from having to answer a push with a `GET
    /v1/interventions/recommend` — which would not be a cache read, it would
    re-run twenty-odd counterfactuals to redisplay the ones just pushed.
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["recommendation"] = "recommendation"
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    zone_id: str
    options: list[Recommendation]
    baseline: ProjectedOutcome = Field(default_factory=ProjectedOutcome)
    sim_t_min: float = 0.0
    horizon_min: float = 0.0
    candidates_evaluated: int = 0
    sweep_ms: float = 0.0

    @classmethod
    def of(cls, result: "RecommendationSet") -> "RecommendationMessage":
        return cls(**result.model_dump(exclude={"generated_at"}))


class ActionMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["action"] = "action"
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    action: AppliedIntervention


class BroadcastMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["broadcast"] = "broadcast"
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    broadcast: Broadcast


class IncidentMessage(BaseModel):
    """PRD §11.4's `{"type": "incident", "incident": {...}}`.

    Carries the report so a client can react immediately, but the portal
    still reads the *list* from `GET /v1/incidents`: a dashboard that joined
    mid-event has to backfill anyway, and merging a pushed row into a polled
    list is how the same report ends up on the feed twice. Phase 6's AI
    clustering will change what an incident *is* — twelve reports collapsing
    into one with a corroboration count — which is another reason the list
    endpoint, not this message, is the thing to trust.
    """

    model_config = ConfigDict(extra="forbid")

    type: Literal["incident"] = "incident"
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    incident: Incident


class TaskMessage(BaseModel):
    model_config = ConfigDict(extra="forbid")

    type: Literal["task"] = "task"
    ts: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    event: Literal["dispatched", "updated"]
    task: Task


# ---------------------------------------------------------------------------
# AI layer (PRD §8, §11.3)
#
# One rule shapes every model here: **the AI proposes, a named human
# executes.** A copilot tool that looks like it acts returns a
# `CopilotProposal` — a described action carrying the exact request an
# operator's Approve click will send — and a generated broadcast is a draft
# until someone approves it. Both halves are written to the ledger, so the
# record reads "the copilot proposed X, this person approved X" rather than
# "X happened".
# ---------------------------------------------------------------------------


class AIStatus(BaseModel):
    """GET /v1/ai/status — whether the layer is configured, and what runs
    without it. An operator should never have to infer this from a 503."""

    model_config = ConfigDict(extra="forbid")

    available: bool
    provider: str = "anthropic"  # which AIProvider is selected — anthropic | openrouter
    model: str
    reason: Optional[str] = None  # why not, when unavailable — names what to set
    languages: list[str] = Field(default_factory=list)
    capabilities: dict[str, bool] = Field(default_factory=dict)


CopilotProposalKind = Literal["broadcast", "marshals", "intervention"]


class CopilotProposal(BaseModel):
    """Something the copilot wants an operator to do.

    `endpoint` and `payload` are the literal request an Approve click sends —
    the proposal is not a description of an action taken elsewhere, it *is*
    the action, unsent. That is what makes "there is no autonomous execution
    path" checkable rather than asserted.
    """

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex)
    kind: CopilotProposalKind
    zone_id: str
    summary: str
    endpoint: str
    payload: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class CopilotMessage(BaseModel):
    """POST /v1/copilot/message body. `history` is the prior turns of this
    conversation — the API is stateless, so the client owns the thread."""

    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1)
    zone_id: Optional[str] = None  # what the operator is looking at, if anything
    history: list[dict[str, Any]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# Multilingual broadcast (PRD §8.2)
# ---------------------------------------------------------------------------


class BroadcastDraft(BaseModel):
    """The structured output the model must return — PRD §8.2.

    Structured rather than prose because the alternative is parsing eight
    languages out of a paragraph, and because a schema is where "every
    language, every channel, or it did not work" gets enforced.
    """

    model_config = ConfigDict(extra="forbid")

    severity: Literal["info", "advisory", "urgent"]
    languages: dict[str, str]  # lang code -> the announcement
    sms_short: dict[str, str]  # <=160 chars per language, for the SMS/IVR fallback
    pa_script: dict[str, str]  # phrasing tuned for a public-address system
    rationale: str = ""  # why this wording, for the operator approving it


class BroadcastDraftRequest(BaseModel):
    """POST /v1/broadcast/draft — generate, do not send."""

    model_config = ConfigDict(extra="forbid")

    zone_ids: list[str] = Field(min_length=1)
    intent: str = Field(min_length=1)  # what the operator wants people to do
    severity: Literal["info", "advisory", "urgent"] = "advisory"


class BroadcastSendRequest(BaseModel):
    """POST /v1/broadcast — send an approved draft (PRD §11.3).

    Splitting generation from sending is not a deviation for its own sake:
    PRD §8.2 requires every generated broadcast to be operator-approved
    before it goes out, and one endpoint that generates *and* sends has no
    moment in which that approval can happen.
    """

    model_config = ConfigDict(extra="forbid")

    zone_ids: list[str] = Field(min_length=1)
    severity: Literal["info", "advisory", "urgent"] = "advisory"
    languages: dict[str, str] = Field(min_length=1)
    sms_short: dict[str, str] = Field(default_factory=dict)
    pa_script: dict[str, str] = Field(default_factory=dict)
    approved_by: str = Field(min_length=1)
    draft_id: Optional[str] = None  # links the sent broadcast to the draft in the ledger


# ---------------------------------------------------------------------------
# Incident normalisation and clustering (PRD §8.3)
# ---------------------------------------------------------------------------


class NormalisedReport(BaseModel):
    """One free-text report, understood.

    `source` is load-bearing. With no Anthropic credentials configured the
    system still clusters — by zone and self-selected category, which is the
    obvious baseline and a much blunter instrument. Every incident says which
    one produced it, because "AI-clustered" and "grouped by dropdown" are very
    different claims to make in a demo.
    """

    model_config = ConfigDict(extra="forbid")

    category: IncidentCategory
    severity: IncidentSeverity
    dedup_key: str  # short slug for *what* is reported, e.g. "barricade-down-east-corridor"
    entities: list[str] = Field(default_factory=list)  # landmarks and objects named
    summary_en: str = ""
    source: Literal["ai", "heuristic"] = "heuristic"


class AfterActionReport(BaseModel):
    """PRD §8.4. `markdown` is streamed to the client as it is generated; this
    is the stored record once it is complete."""

    model_config = ConfigDict(extra="forbid")

    id: str = Field(default_factory=lambda: uuid4().hex)
    subject: str  # an alert id, or "event" for the whole scenario
    title: str
    markdown: str
    generated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    sim_t_min: float = 0.0
