"""
CrowdShield Core — FastAPI app. Serves the twin, runs the CTM simulator, and
drives the tick path (fuse -> risk -> alert gate -> publish, see
app/pipeline.py), streaming scored zone state and alerts over WebSocket
(PRD §11.1, §11.2, §11.3, §11.4).

Multi-modal sensing (privacy-gated phone mesh, vision edge) and fusion across
them are implemented — see app/mesh.py, app/vision/, app/fusion.py. The
zone forecast trajectory (app/sim/propagate.py), audit ledger (app/ledger.py)
and incident reports (app/incidents.py) back the Command portal's drill-down,
Audit, and Incidents views (PRD §9.1-§9.2).

The counterfactual intervention engine (app/interventions.py), its execution
fan-out — marshal tasks (app/tasks.py) and affected-zone broadcasts — and
risk-weighted safe routing (app/routing.py) are served here too (PRD §7,
§11.2). The AI layer is a later phase: incidents are stored as reported with
no clustering, and a broadcast carries the operator's own language only.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, Query, WebSocket, WebSocketDisconnect
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from app.alerting import AlertEvent
from app.config import Config, get_config
from app.interventions import describe
from app.pipeline import Pipeline
from app.ai import broadcast as ai_broadcast
from app.ai import reports as ai_reports
from app.ai.brief import venue_brief
from app.ai.client import AIClient, AIUnavailable
from app.ai.copilot import Copilot, sse
from app.ai.tools import CopilotContext
from app.marshals import zone_brief
from app.routing import NoRoute, safe_route
from app.schemas import (
    ActionMessage,
    AfterActionReport,
    AIStatus,
    Alert,
    AlertMessage,
    AppliedIntervention,
    AuditEntry,
    Broadcast,
    BroadcastDraft,
    BroadcastDraftRequest,
    BroadcastMessage,
    BroadcastSendRequest,
    CopilotMessage,
    CopilotProposal,
    ForecastPoint,
    Incident,
    IncidentCreate,
    IncidentMessage,
    IncidentPatch,
    InterventionAction,
    InterventionOutcome,
    Marshal,
    MarshalCheckIn,
    MeshReportBatch,
    ObservationBatch,
    RecommendationMessage,
    RecommendationSet,
    SafeRoute,
    SimMessage,
    SimulateRequest,
    ApplyRequest,
    Task,
    TaskCreate,
    TaskMessage,
    TaskPatch,
    TickMessage,
    TwinVenue,
    ZoneBrief,
    ZoneForecastOut,
    ZoneState,
)
from app.sim.engine import CTMEngine
from app.sim.loader import load_scenario
from app.twin import Twin

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("crowdshield")

REPO_ROOT = Path(__file__).resolve().parents[3]
TWIN_PATH = REPO_ROOT / "data" / "venue" / "mela-ground.twin.json"
DEFAULT_SCENARIO_PATH = REPO_ROOT / "data" / "scenarios" / "darshan-surge.yaml"


class ConnectionManager:
    """Tracks live WebSocket clients and broadcasts Pydantic messages to all
    of them, dropping any connection that's gone dead (PRD §11.4)."""

    def __init__(self) -> None:
        self._connections: set[WebSocket] = set()

    async def connect(self, ws: WebSocket) -> None:
        await ws.accept()
        self._connections.add(ws)

    def disconnect(self, ws: WebSocket) -> None:
        self._connections.discard(ws)

    async def broadcast(self, message: BaseModel) -> None:
        if not self._connections:
            return
        payload = message.model_dump_json()
        dead = []
        for ws in self._connections:
            try:
                await ws.send_text(payload)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)


class SimController:
    """Playback control over a CTMEngine (PRD §11.3 /v1/sim/control).

    `speed` scales wall-clock cadence, not the physics dt: each step() call
    always advances one tick of simulated time (that's what the CTM's
    capacity math is calibrated against — see engine.py); speed instead
    changes how often, in real time, we call step(). At speed=1 the sim
    advances in lockstep with the wall clock; at speed=8 it advances 8x
    faster than the wall clock.
    """

    def __init__(self, engine: CTMEngine, pipeline: Pipeline, manager: ConnectionManager):
        self.engine = engine
        self.pipeline = pipeline
        self.manager = manager
        self.running = False
        self.speed = 1.0
        self._lock = asyncio.Lock()

    @property
    def scenario_name(self) -> str:
        return self.engine.scenario.name

    async def start(self) -> None:
        self.running = True

    async def pause(self) -> None:
        self.running = False

    async def set_speed(self, speed: float) -> None:
        self.speed = max(1.0, min(16.0, speed))

    def _seek_blocking(self, t_min: float) -> list[AlertEvent]:
        self.engine.reset()
        self.pipeline.reset()
        target = max(0.0, t_min)
        events: list[AlertEvent] = []
        while self.engine.state.t_min < target:
            ticks = self.engine.step()
            events += self.pipeline.process_tick(ticks).alert_events
        return events

    async def seek(self, t_min: float) -> list[AlertEvent]:
        """Deterministic fast-forward from t=0.

        Every intermediate tick goes through the full pipeline, not just the
        CTM: rate-of-change regressions, Holt windows, level hysteresis and
        alert persistence are all stateful over ticks, so a seek that only
        advanced the physics would land on a state no live run ever produces —
        a corridor at 5 p/m^2 with no trend behind it and no alert open.

        Run on a worker thread, for the same reason `run_locked` is: with the
        synthetic lanes on, one tick is ~85 ms of straight-line CPU (dense
        optical flow dominates), so replaying to the crush is ~50 s of it.
        On the event loop that stalls every WebSocket in the building — the
        dashboard freezes mid-scrub, which is precisely the demo control
        this endpoint exists to make smooth. The lock still serialises it
        against the tick loop and the counterfactual sweep.
        """
        async with self._lock:
            return await asyncio.to_thread(self._seek_blocking, t_min)

    async def reset(self) -> None:
        async with self._lock:
            self.engine.reset()
            self.pipeline.reset()
            self.running = False
            self.speed = 1.0

    def _tick_blocking(self):
        ticks = self.engine.step()
        return self.pipeline.process_tick(ticks)

    async def tick_once(self):
        # Off-thread for the same reason as `seek` — see there. One tick is
        # ~85 ms with the synthetic lanes on, and at 16x the whole tick
        # budget is 125 ms, so running it inline leaves almost nothing for
        # the broadcast it is supposed to be feeding.
        async with self._lock:
            return await asyncio.to_thread(self._tick_blocking)

    async def run_locked(self, fn, *args, **kwargs):
        """Run something that reads (or reconfigures) live crowd state.

        Two reasons for the ceremony. The lock, because a counterfactual
        sweep seeds itself from the simulator's occupancy and a tick landing
        mid-sweep would have half the candidates projecting from a different
        instant than the baseline they are scored against. The thread,
        because a sweep is ~0.2 s of straight-line CPU and the tick loop
        shares this event loop — blocking it would stall the WebSocket
        stream every time an alert opened.
        """
        async with self._lock:
            return await asyncio.to_thread(fn, *args, **kwargs)

    def status_message(self) -> SimMessage:
        return SimMessage(
            state="running" if self.running else "paused" if self.engine.state.t_min > 0 else "stopped",
            t_min=self.engine.state.t_min,
            speed=self.speed,
            scenario=self.scenario_name,
            duration_min=self.engine.scenario.duration_min,
        )


class App:
    """Holds process-lifetime singletons — avoids reaching for module-level
    globals mutated from request handlers, a background task, and tests."""

    cfg: Config
    twin: Twin
    engine: CTMEngine
    pipeline: Pipeline
    manager: ConnectionManager
    sim: SimController
    ai: AIClient
    copilot: Copilot


state = App()


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.cfg = get_config()
    state.twin = Twin.load(TWIN_PATH)
    scenario = load_scenario(DEFAULT_SCENARIO_PATH, state.twin)
    state.engine = CTMEngine(state.twin, scenario, tick_seconds=state.cfg.simulation.tick_seconds)
    state.pipeline = Pipeline(state.twin, state.engine, state.cfg)
    state.manager = ConnectionManager()
    state.sim = SimController(state.engine, state.pipeline, state.manager)
    state.ai = AIClient(state.cfg.ai, system=venue_brief(state.twin, state.cfg))
    state.copilot = Copilot(state.ai, state.pipeline.proposals)
    logger.info("Loaded %s", state.twin.summary())
    logger.info("Loaded scenario '%s'", scenario.name)
    logger.info("AI layer: %s", state.ai.describe())

    task = asyncio.create_task(_tick_loop())
    yield
    task.cancel()
    await state.ai.aclose()


async def _broadcast_alerts(events: list[AlertEvent]) -> None:
    _audit_alert_events(events)
    for ev in events:
        await state.manager.broadcast(AlertMessage(event=ev.kind, alert=ev.alert))
        if ev.kind == "opened":
            logger.info(
                "ALERT %s %s CRS %.1f (%s) TTC %s min at t=%.2f",
                ev.alert.zone_id, ev.alert.level, ev.alert.crs, ev.alert.basis,
                ev.alert.ttc_min, ev.alert.opened_at_sim_min or 0.0,
            )


async def _push_recommendations(zone_id: str) -> RecommendationSet:
    """Sweep and push. PRD §7.1 starts the engine "when a zone escalates to
    Orange or above", which is exactly when an alert opens — an operator
    should never have to ask for the options, and by the time they read the
    alert the cards are already there. Recomputed on demand as well, and
    again after an approval, since the venue the options were enumerated
    against has just changed."""
    result = await state.sim.run_locked(state.pipeline.interventions.recommend, zone_id)
    await state.manager.broadcast(RecommendationMessage.of(result))
    logger.info(
        "RECOMMEND %s — %d candidates in %.0f ms, %d shown",
        zone_id, result.candidates_evaluated, result.sweep_ms, len(result.options),
    )
    return result


def _audit_alert_events(events: list[AlertEvent]) -> None:
    """Ledger the open/close half of an alert's life — not "updated", which
    fires on every notable tick a live alert stays open, and an audit trail
    of "still red, still red, still red" is not one an operator can read
    (PRD §11.5, §12.1 principle 6). Open and close are the two events with a
    discrete before/after an inquiry would actually ask about.

    Called separately from the WS broadcast (`_broadcast_alerts`, and the
    `seek` branch of `sim_control` below) because the two have different
    jobs: a connected dashboard wants only the *current* picture after a
    seek, not a burst replaying every alert that opened and closed along the
    way (see that handler's own comment) — but the audit ledger's entire
    point is that full history, so it always gets the complete event list a
    seek or a live tick actually produced."""
    for ev in events:
        if ev.kind not in ("opened", "closed"):
            continue
        state.pipeline.ledger.append(
            actor="system",
            event_type=f"alert_{ev.kind}",
            payload={
                "alert_id": ev.alert.id,
                "zone_id": ev.alert.zone_id,
                "level": ev.alert.level,
                "crs": ev.alert.crs,
                "basis": ev.alert.basis,
                "ttc_min": ev.alert.ttc_min,
                "corroborated_by": ev.alert.corroborated_by,
            },
        )


async def _tick_loop() -> None:
    """Background driver: when running, advances the sim and broadcasts a
    TickMessage every tick of *simulated* time, paced by `speed`.

    Paced against a deadline, not by sleeping a whole interval after the
    work. Sleeping `tick_seconds / speed` *after* a tick makes the real
    period (work + interval), so the sim runs slower than the speed the
    transport bar is displaying — and worse the faster you ask for, since
    the work is a fixed ~85 ms against an interval that keeps shrinking:
    8x measured 5x, 16x measured 9x. The deadline absorbs the work instead.
    A deadline that has already passed (the sim cannot keep up, or speed was
    just raised) yields rather than sleeping, and is reset from `now` so a
    slow stretch doesn't bank a burst of catch-up ticks.
    """
    try:
        deadline = time.monotonic()
        while True:
            if state.sim.running and state.engine.state.t_min >= state.engine.scenario.duration_min:
                state.sim.running = False
            if state.sim.running:
                result = await state.sim.tick_once()
                await state.manager.broadcast(TickMessage(zones=result.zones))
                await _broadcast_alerts(result.alert_events)
                for ev in result.alert_events:
                    if ev.kind == "opened":
                        await _push_recommendations(ev.alert.zone_id)
                await state.manager.broadcast(state.sim.status_message())
                deadline += state.engine.tick_seconds / state.sim.speed
                remaining = deadline - time.monotonic()
                if remaining > 0:
                    await asyncio.sleep(remaining)
                else:
                    deadline = time.monotonic()
                    await asyncio.sleep(0)
            else:
                await asyncio.sleep(0.2)
                deadline = time.monotonic()
    except asyncio.CancelledError:
        pass


app = FastAPI(title="CrowdShield Core", lifespan=lifespan)


# ---------------------------------------------------------------------------
# Twin & state (PRD §11.1)
# ---------------------------------------------------------------------------


@app.get("/v1/twin", response_model=TwinVenue)
def get_twin() -> TwinVenue:
    return state.twin.venue


@app.get("/v1/state", response_model=list[ZoneState])
def get_state() -> list[ZoneState]:
    return list(state.pipeline.store.latest.values())


@app.get("/v1/zones/{zone_id}", response_model=ZoneState)
def get_zone(zone_id: str) -> ZoneState:
    if zone_id not in state.pipeline.store.latest:
        raise HTTPException(404, f"Unknown zone '{zone_id}'")
    return state.pipeline.store.latest[zone_id]


_DURATION = re.compile(r"^(\d+(?:\.\d+)?)\s*([smh])$")


def _parse_window(window: str) -> float:
    """`30m` / `90s` / `2h` -> seconds. Of *simulated* time: the buffer is one
    entry per tick, so at 8x playback a 30-minute window is 30 minutes of
    scenario, not of wall clock."""
    match = _DURATION.match(window.strip().lower())
    if not match:
        raise HTTPException(422, f"Bad window '{window}' — use e.g. 90s, 30m, 2h")
    value, unit = float(match.group(1)), match.group(2)
    return value * {"s": 1.0, "m": 60.0, "h": 3600.0}[unit]


@app.get("/v1/zones/{zone_id}/history", response_model=list[ZoneState])
def get_zone_history(zone_id: str, window: str = "30m") -> list[ZoneState]:
    """Scored time-series for charts (PRD §11.1)."""
    if zone_id not in state.pipeline.store.latest:
        raise HTTPException(404, f"Unknown zone '{zone_id}'")
    n = state.pipeline.store.ticks_for_window(_parse_window(window))
    return state.pipeline.store.history_window(zone_id, n=n)


@app.get("/v1/zones/{zone_id}/forecast", response_model=ZoneForecastOut)
def get_zone_forecast(zone_id: str) -> ZoneForecastOut:
    """The twin-propagation trajectory behind the zone drill-down's
    actual-vs-predicted chart (PRD §9.1 task 4.4, §6.5 estimator 2). Pulled
    on demand rather than pushed over the WS stream, since it only changes
    once every `forecast_refresh_ticks` — see app/sim/propagate.py."""
    if zone_id not in state.pipeline.store.zone_ids:
        raise HTTPException(404, f"Unknown zone '{zone_id}'")
    forecast = state.pipeline.risk.forecast_for(zone_id)
    if forecast is None:
        return ZoneForecastOut(zone_id=zone_id)
    return ZoneForecastOut(
        zone_id=zone_id,
        ttc_min=forecast.ttc_min,
        peak_crs=forecast.peak_crs,
        peak_at_min=forecast.peak_at_min,
        trajectory=[ForecastPoint(t_min_ahead=t, crs=c, pressure=p) for t, c, p in forecast.trajectory],
    )


@app.post("/v1/observations")
async def post_observations(batch: ObservationBatch) -> dict:
    """The one ingest door every already-anonymised sensing lane uses (PRD
    §5.1) — a real vision worker (`apps/api/app/vision/worker.py`, run as its
    own edge process per PRD §5.3) posts here directly. Raw, pre-privacy-gate
    phone reports do **not** come through this door — see `/v1/mesh/reports`."""
    unknown = [o.zone_id for o in batch.observations if o.zone_id not in state.pipeline.store.zone_ids]
    if unknown:
        raise HTTPException(422, f"Unknown zone_id(s): {sorted(set(unknown))}")
    state.pipeline.store.ingest_observations(batch.observations)
    return {"accepted": len(batch.observations)}


@app.post("/v1/mesh/reports")
async def post_mesh_reports(batch: MeshReportBatch) -> dict:
    """Lane A's real door (PRD §5.2): raw per-phone reports, pre-aggregation
    and pre-privacy-gate. They are pooled here and aggregated into
    Observations by `app/mesh.py` on the pipeline's own cadence — this
    endpoint only buffers; it does not publish anything on its own, so a
    zone below k-anonymity never becomes visible just because a request
    landed. See PRD §5.5 and docs/PRIVACY_AND_COMPLIANCE.md."""
    unknown = [r.zone_id for r in batch.reports if r.zone_id not in state.pipeline.store.zone_ids]
    if unknown:
        raise HTTPException(422, f"Unknown zone_id(s): {sorted(set(unknown))}")
    state.pipeline.mesh_adapter.ingest(batch.reports)
    return {"accepted": len(batch.reports)}


@app.get("/v1/privacy/status")
def privacy_status() -> dict:
    """PRD §11.3: live evidence of what the privacy gate is doing this
    moment — which zones are currently mesh-suppressed below k, which are
    publishing, and the k/epsilon it is enforcing. Not a claim in a document;
    a number produced by the same code path every mesh Observation goes
    through."""
    status = state.pipeline.mesh_adapter.status
    return {
        "k_anonymity": status.k_anonymity,
        "dp_epsilon": status.dp_epsilon,
        "reporting_zones": status.reporting_zones,
        "suppressed_zones": status.suppressed_zones,
        "distinct_reporters": status.distinct_reporters,
    }


# ---------------------------------------------------------------------------
# Alerts (PRD §11.2)
# ---------------------------------------------------------------------------


@app.get("/v1/alerts", response_model=list[Alert])
def get_alerts(active: bool = True) -> list[Alert]:
    """Open alerts with their TTC and factor decomposition. `active=false`
    also returns closed ones, which is what an after-action review reads."""
    alerts = state.pipeline.alerts.active if active else state.pipeline.alerts.all_alerts()
    return sorted(alerts, key=lambda a: a.crs, reverse=True)


class AlertPatch(BaseModel):
    state: Literal["acknowledged"]


@app.patch("/v1/alerts/{alert_id}", response_model=Alert)
async def patch_alert(alert_id: str, patch: AlertPatch) -> Alert:
    """Acknowledge an alert. Acknowledging says an operator has seen it — it
    does not clear it; only the risk falling back through the hysteresis band
    closes an alert, so nobody can make a live crush disappear from the board
    by clicking on it."""
    alert = state.pipeline.alerts.get(alert_id)
    if alert is None:
        raise HTTPException(404, f"Unknown alert '{alert_id}'")
    if alert.state == "closed":
        raise HTTPException(409, "Alert is already closed")
    alert.state = patch.state
    state.pipeline.ledger.append(
        actor="operator",
        event_type="alert_acknowledged",
        payload={"alert_id": alert.id, "zone_id": alert.zone_id, "crs": alert.crs},
    )
    await state.manager.broadcast(AlertMessage(event="updated", alert=alert))
    return alert


# ---------------------------------------------------------------------------
# Incidents (PRD §10.1, §11.3) — citizen/marshal reports. AI clustering
# (PRD §8.3) is Phase 6; every report is its own Incident here.
# ---------------------------------------------------------------------------


@app.post("/v1/incidents", response_model=Incident)
async def post_incident(body: IncidentCreate) -> Incident:
    """File a report (PRD §10.1) and fold it into an incident (PRD §8.3).

    Never requires the AI layer. With credentials the model reads the free
    text — in any of eight languages — and produces the dedup key that lets
    "fence is down" and its Hindi equivalent land on the same incident;
    without them the report clusters by zone and self-selected category
    instead. Both paths return an `Incident` whose `normalised_by` says which
    one ran, and the returned incident may be one the caller has seen before,
    with its corroboration count raised.
    """
    if body.zone_id not in state.pipeline.store.zone_ids:
        raise HTTPException(422, f"Unknown zone_id '{body.zone_id}'")
    normalised = await ai_reports.normalise(state.ai, body, state.twin.zone(body.zone_id).name)
    incident = state.pipeline.incidents.create(body, normalised, sim_t_min=state.engine.state.t_min)
    await state.manager.broadcast(IncidentMessage(incident=incident))
    return incident


@app.get("/v1/incidents", response_model=list[Incident])
def get_incidents() -> list[Incident]:
    return state.pipeline.incidents.list()


@app.patch("/v1/incidents/{incident_id}", response_model=Incident)
async def patch_incident(incident_id: str, patch: IncidentPatch) -> Incident:
    incident = state.pipeline.incidents.set_status(incident_id, patch.status)
    if incident is None:
        raise HTTPException(404, f"Unknown incident '{incident_id}'")
    await state.manager.broadcast(IncidentMessage(incident=incident))
    return incident


# ---------------------------------------------------------------------------
# Intervention engine (PRD §7, §11.2)
#
# Route order matters: `/recommend`, `/simulate` and `/apply` are declared
# before `/{intervention_id}` so the literal paths are not swallowed by the
# parameterised one.
# ---------------------------------------------------------------------------


@app.get("/v1/interventions/recommend", response_model=RecommendationSet)
async def recommend_interventions(zone: str) -> RecommendationSet:
    """Ranked counterfactuals for a zone (PRD §7.2). Every candidate is
    projected from *this* instant, so the answer is only true for the moment
    it was asked — `sim_t_min` on the response says which moment that was."""
    _require_zone(zone)
    return await _push_recommendations(zone)


@app.post("/v1/interventions/simulate", response_model=InterventionOutcome)
async def simulate_intervention(req: SimulateRequest) -> InterventionOutcome:
    """The counterfactual for an arbitrary action set — the primitive
    `/recommend` sweeps with, exposed on its own so an operator can ask about
    something the engine did not think to enumerate (PRD §11.2)."""
    _require_zone(req.zone_id, 422)
    _validate_actions(req.actions)
    return await state.sim.run_locked(state.pipeline.interventions.simulate, req.zone_id, req.actions)


@app.post("/v1/interventions/apply", response_model=AppliedIntervention)
async def apply_intervention(req: ApplyRequest) -> AppliedIntervention:
    """Execute an approved action set (PRD §7.4).

    `approved_by` is required by the request schema and never defaulted: the
    absence of an autonomous execution path is a design position, not an
    oversight, so there is no way to reach this handler without a named
    human attached to what happens next.
    """
    _require_zone(req.zone_id, 422)
    actions = _resolve_actions(req)
    _validate_actions(actions)

    occupancy = {z.zone_id: float(z.occupancy) for z in state.pipeline.store.latest.values()}
    intervention, tasks, broadcast = await state.sim.run_locked(
        state.pipeline.interventions.apply,
        req.zone_id,
        actions,
        req.approved_by,
        req.note,
        occupancy,
    )
    logger.info(
        "APPLY %s by %s at t=%.2f — %s",
        req.zone_id, req.approved_by, intervention.approved_at_sim_min,
        " + ".join(a.label or describe(state.twin, a, state.cfg) for a in actions),
    )

    await state.manager.broadcast(ActionMessage(action=intervention))
    for task in tasks:
        await state.manager.broadcast(TaskMessage(event="dispatched", task=task))
    if broadcast is not None:
        await _translate_broadcast(broadcast, req.zone_id)
        await state.manager.broadcast(BroadcastMessage(broadcast=broadcast))
    # The venue the previous options were enumerated against no longer exists.
    await _push_recommendations(req.zone_id)
    return intervention


async def _translate_broadcast(broadcast: Broadcast, zone_id: str) -> None:
    """Fill an approved intervention's broadcast out into eight languages.

    The fan-out composes its announcement synchronously, inside the apply
    path, in the operator's own language — that has to work with no
    credentials, so it cannot be a model call. This upgrades the same record
    in place when the AI layer is there, which is the whole difference PRD
    §8.2 makes to it: same broadcast, eight languages and three channels
    instead of one and one. A failure here leaves the English announcement
    intact rather than losing it.
    """
    if not state.ai.available:
        return
    intent = broadcast.languages.get("en", "")
    try:
        draft = await ai_broadcast.generate(
            state.ai, state.twin, state.cfg,
            zone_ids=broadcast.zone_ids, intent=intent, severity=broadcast.severity,
            situation=_situation(zone_id),
        )
    except (AIUnavailable, Exception) as exc:  # noqa: BLE001 - never lose the broadcast over this
        logger.warning("broadcast translation failed, keeping the composed English: %s", exc)
        return
    broadcast.languages = draft.languages
    broadcast.sms_short = draft.sms_short
    broadcast.pa_script = draft.pa_script
    state.pipeline.ledger.append(
        actor="system",
        event_type="broadcast_translated",
        payload={"broadcast_id": broadcast.id, "languages": sorted(draft.languages)},
    )


@app.get("/v1/interventions", response_model=list[AppliedIntervention])
def list_interventions() -> list[AppliedIntervention]:
    return state.pipeline.interventions.store.list()


@app.get("/v1/interventions/{intervention_id}", response_model=AppliedIntervention)
def get_intervention(intervention_id: str) -> AppliedIntervention:
    """One executed intervention, including the observed curve accumulated
    since — PRD §7.4's predicted-versus-actual overlay."""
    intervention = state.pipeline.interventions.store.get(intervention_id)
    if intervention is None:
        raise HTTPException(404, f"Unknown intervention '{intervention_id}'")
    return intervention


@app.get("/v1/broadcasts", response_model=list[Broadcast])
def list_broadcasts() -> list[Broadcast]:
    return list(reversed(state.pipeline.interventions.broadcasts))


def _require_zone(zone_id: str, status: int = 404) -> None:
    """404 when the zone id came from the path or query — it names the
    resource being asked for. 422 when it came from a request body, matching
    `/v1/observations` and `/v1/incidents`, where it is one field among
    several and the request is simply malformed."""
    if zone_id not in state.pipeline.store.zone_ids:
        raise HTTPException(status, f"Unknown zone '{zone_id}'")


def _validate_actions(actions: list[InterventionAction]) -> None:
    """Reject an action naming a gate, passage or zone this venue does not
    have before it reaches the twin, so a typo is a 422 rather than a
    KeyError inside the CTM."""
    if not actions:
        raise HTTPException(422, "At least one action is required")
    twin = state.twin
    for action in actions:
        if action.type in ("OPEN_GATE", "CLOSE_GATE", "METER_GATE", "OPEN_EMERGENCY_EXIT"):
            if action.target not in twin.gates:
                raise HTTPException(422, f"Unknown gate '{action.target}'")
            if action.type == "METER_GATE" and "rate_pps" not in action.params:
                raise HTTPException(422, "METER_GATE requires params.rate_pps")
        elif action.type in ("ONE_WAY", "DIVERT"):
            if action.target not in twin.edges:
                raise HTTPException(422, f"Unknown passage '{action.target}'")
            if action.type == "ONE_WAY" and action.params.get("direction") not in ("fwd", "rev"):
                raise HTTPException(422, "ONE_WAY requires params.direction of 'fwd' or 'rev'")
        elif action.target not in twin.zones:
            raise HTTPException(422, f"Unknown zone '{action.target}'")


def _resolve_actions(req: ApplyRequest) -> list[InterventionAction]:
    """Quoted recommendation, or actions posted directly (PRD §7.3's Modify
    path). A recommendation id is resolved against the set that was actually
    offered, so an operator cannot approve an option the engine never made."""
    if req.actions:
        return req.actions
    if req.recommendation_id is None:
        raise HTTPException(422, "Provide either recommendation_id or actions")
    offered = state.pipeline.interventions.last_recommendations(req.zone_id)
    if offered is None:
        raise HTTPException(409, f"No recommendations have been generated for {req.zone_id}")
    for option in offered.options:
        if option.id == req.recommendation_id:
            return option.actions
    raise HTTPException(404, f"Unknown recommendation '{req.recommendation_id}' for {req.zone_id}")


# ---------------------------------------------------------------------------
# Marshal tasks (PRD §11.2) — the dispatch half of §7.4's fan-out.
# ---------------------------------------------------------------------------


@app.get("/v1/tasks", response_model=list[Task])
def list_tasks(marshal: str | None = None, zone: str | None = None) -> list[Task]:
    return state.pipeline.tasks.list(marshal_id=marshal, zone_id=zone)


@app.post("/v1/tasks", response_model=Task)
async def dispatch_zone_task(body: TaskCreate) -> Task:
    """Dispatch into a zone's queue, unassigned (PRD §11.2's task model with
    the roster deferred to Phase 7 — see app/tasks.py). This is what an
    approved copilot marshal proposal posts to; `POST /v1/marshals/{id}/tasks`
    is the same thing addressed to a named person."""
    _require_zone(body.zone_id, 422)
    task = state.pipeline.tasks.dispatch(
        zone_id=body.zone_id, instruction=body.instruction, reason=body.reason, urgency=body.urgency
    )
    state.pipeline.ledger.append(
        actor="operator",
        event_type="task_dispatched",
        payload={"task_id": task.id, "marshal_id": None, "zone_id": task.zone_id, "instruction": task.instruction},
    )
    await state.manager.broadcast(TaskMessage(event="dispatched", task=task))
    return task


@app.post("/v1/marshals/{marshal_id}/tasks", response_model=Task)
async def dispatch_task(marshal_id: str, body: TaskCreate) -> Task:
    _require_zone(body.zone_id, 422)
    task = state.pipeline.tasks.dispatch(
        zone_id=body.zone_id,
        instruction=body.instruction,
        reason=body.reason,
        urgency=body.urgency,
        marshal_id=marshal_id,
    )
    state.pipeline.ledger.append(
        actor="operator",
        event_type="task_dispatched",
        payload={"task_id": task.id, "marshal_id": marshal_id, "zone_id": task.zone_id, "instruction": task.instruction},
    )
    await state.manager.broadcast(TaskMessage(event="dispatched", task=task))
    return task


@app.patch("/v1/tasks/{task_id}", response_model=Task)
async def patch_task(task_id: str, patch: TaskPatch) -> Task:
    """Marshal status transition. Forward-only — see app/tasks.py."""
    try:
        task = state.pipeline.tasks.set_status(task_id, patch.status)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    if task is None:
        raise HTTPException(404, f"Unknown task '{task_id}'")
    await state.manager.broadcast(TaskMessage(event="updated", task=task))
    return task


# ---------------------------------------------------------------------------
# The marshal's own view (PRD §10.2) — Phase 7.
# ---------------------------------------------------------------------------


@app.get("/v1/marshals", response_model=list[Marshal])
def list_marshals() -> list[Marshal]:
    """The roster: who is on duty, roughly where, and how much they are
    carrying (PRD §10.2). Stale entries are dropped by the store rather than
    shown greyed out — a roster's job is to make a coverage gap visible, and a
    marshal whose phone died reads as coverage if they are still listed."""
    return state.pipeline.marshals.list(state.pipeline.tasks)


@app.post("/v1/marshals/{marshal_id}/presence", response_model=Marshal)
def marshal_check_in(marshal_id: str, body: MarshalCheckIn) -> Marshal:
    """A marshal's phone reporting in. Zone-level only; see app/marshals.py
    for why this is the one identified record in the system."""
    if body.zone_id is not None:
        _require_zone(body.zone_id, 422)
    return state.pipeline.marshals.check_in(marshal_id, body.zone_id, body.name)


@app.get("/v1/zones/{zone_id}/brief", response_model=ZoneBrief)
def get_zone_brief(zone_id: str) -> ZoneBrief:
    """PRD §10.2's Zone Brief — the zone's live state and what is heading
    toward it. The headline is the arrival, not the density: a marshal can see
    the crowd they are standing in, not the one behind the wall."""
    _require_zone(zone_id)
    return zone_brief(state.twin, state.pipeline.store.latest, zone_id, state.cfg)


# ---------------------------------------------------------------------------
# Risk-weighted safe routing (PRD §4.4, §11.2)
# ---------------------------------------------------------------------------


@app.get("/v1/routes/safe", response_model=SafeRoute)
def get_safe_route(
    from_zone: str = Query(alias="from"),
    to: str = Query(default="EXIT"),
) -> SafeRoute:
    """`to` is a zone id, or `EXIT` for the nearest safe way out. The response
    carries the shortest route as well, because the claim being made is a
    comparison (PRD §4.4)."""
    _require_zone(from_zone)
    if to not in ("EXIT", "OUTSIDE", "exit", "outside"):
        _require_zone(to)
    try:
        return safe_route(state.twin, state.pipeline.store.latest, from_zone, to, state.cfg)
    except NoRoute as exc:
        raise HTTPException(409, str(exc)) from exc


# ---------------------------------------------------------------------------
# AI layer (PRD §8, §11.3)
#
# Every endpoint here answers 503 with a reason an operator can act on when no
# credentials are configured, rather than 500. A missing key is a deployment
# state, not a fault, and a control room that reads "internal server error"
# will page somebody at 2 a.m. over an unset environment variable.
# ---------------------------------------------------------------------------


@app.get("/v1/ai/status", response_model=AIStatus)
def ai_status() -> AIStatus:
    """Whether the AI layer is configured, and what still works without it —
    so the portal can say so plainly instead of making an operator infer it
    from a failed request."""
    available = state.ai.available
    return AIStatus(
        available=available,
        provider=state.ai.provider_key,
        model=state.ai.model,
        reason=state.ai.unavailable_reason,
        languages=list(state.cfg.ai.languages),
        capabilities={
            "copilot": available,
            "broadcast_generation": available,
            "incident_normalisation": available,
            "after_action_report": available,
            # Reports still cluster with no AI — by zone and self-selected
            # category. Cruder, labelled as such on every incident, and the
            # reason filing a report never depends on a key being present.
            "incident_clustering": True,
        },
    )


def _require_ai() -> None:
    reason = state.ai.unavailable_reason
    if reason is not None:
        raise HTTPException(503, f"AI layer unavailable: {reason}")


class _LiveContext(CopilotContext):
    """The copilot's window onto the running system.

    Everything goes through `run_locked`, which is not paranoia: a
    counterfactual seeded from a venue caught mid-tick, or a zone read while
    the tick loop is halfway through committing it, would give the copilot a
    picture no operator is looking at — and it would be the copilot's numbers
    that were wrong, not the dashboard's.
    """

    async def zone_state(self, zone_id: str) -> dict:
        if zone_id not in state.pipeline.store.latest:
            return {"error": f"unknown zone '{zone_id}'", "known_zones": sorted(state.pipeline.store.zone_ids)}
        zone = state.pipeline.store.latest[zone_id]
        forecast = state.pipeline.risk.forecast_for(zone_id)
        return {
            "zone_id": zone_id,
            "name": state.twin.zone(zone_id).name,
            "sim_t_min": round(state.engine.state.t_min, 2),
            **zone.model_dump(mode="json", exclude={"ts"}),
            "forecast_peak_crs": round(forecast.peak_crs, 1) if forecast else None,
            "forecast_ttc_min": forecast.ttc_min if forecast else None,
        }

    async def venue_summary(self) -> dict:
        zones = sorted(state.pipeline.store.latest.values(), key=lambda z: z.crs, reverse=True)
        return {
            "sim_t_min": round(state.engine.state.t_min, 2),
            "scenario": state.sim.scenario_name,
            "total_occupancy": sum(z.occupancy for z in zones),
            "zones": [
                {
                    "zone_id": z.zone_id,
                    "name": state.twin.zone(z.zone_id).name,
                    "crs": round(z.crs, 1),
                    "level": z.level,
                    "density": round(z.density, 3),
                    "ttc_min": z.ttc_min,
                    "confidence": round(z.confidence, 3),
                    "sources": z.sources,
                }
                for z in zones
            ],
            "open_alerts": [
                {"zone_id": a.zone_id, "level": a.level, "crs": round(a.crs, 1), "basis": a.basis,
                 "ttc_min": a.ttc_min, "corroborated_by": a.corroborated_by, "drivers": a.drivers}
                for a in state.pipeline.alerts.active
            ],
            "applied_interventions": [
                {"zone_id": i.zone_id, "at_sim_min": i.approved_at_sim_min,
                 "actions": [a.label for a in i.actions], "approved_by": i.approved_by}
                for i in state.pipeline.interventions.store.list()
            ],
        }

    async def zone_history(self, zone_id: str, window: str) -> dict:
        if zone_id not in state.pipeline.store.latest:
            return {"error": f"unknown zone '{zone_id}'"}
        try:
            seconds = _parse_window(window)
        except HTTPException:
            seconds = 600.0
        n = state.pipeline.store.ticks_for_window(seconds)
        history = state.pipeline.store.history_window(zone_id, n=n)
        if not history:
            return {"zone_id": zone_id, "window": window, "samples": [], "note": "no history yet"}
        # Thinned to about twenty points: the model needs the shape of the
        # curve, not four hundred samples of it.
        step = max(1, len(history) // 20)
        return {
            "zone_id": zone_id,
            "window": window,
            "peak_crs": round(max(h.crs for h in history), 1),
            "first_crs": round(history[0].crs, 1),
            "last_crs": round(history[-1].crs, 1),
            "samples": [
                {"crs": round(h.crs, 1), "density": round(h.density, 3),
                 "pressure": round(h.pressure, 4), "occupancy": h.occupancy}
                for h in history[::step]
            ],
        }

    async def counterfactual(self, zone_id: str, actions: list) -> dict:
        if zone_id not in state.pipeline.store.latest:
            return {"error": f"unknown zone '{zone_id}'"}
        try:
            parsed = [InterventionAction(**a) for a in actions]
            _validate_actions(parsed)
        except HTTPException as exc:
            return {"error": exc.detail}
        except Exception as exc:  # noqa: BLE001 - malformed model output is a tool error, not a 500
            return {"error": f"could not read the action set: {exc}"}
        outcome = await state.sim.run_locked(state.pipeline.interventions.simulate, zone_id, parsed)
        return outcome.model_dump(mode="json", exclude={"baseline": {"trajectory"}, "projected": {"trajectory"}})

    async def propose_broadcast(self, zone_id: str, intent: str, languages: list[str]) -> CopilotProposal:
        name = state.twin.zone(zone_id).name if zone_id in state.twin.zones else zone_id
        proposal = CopilotProposal(
            kind="broadcast",
            zone_id=zone_id,
            summary=f"Announce to {name}: {intent}",
            endpoint="/v1/broadcast/draft",
            payload={"zone_ids": [zone_id], "intent": intent,
                     "severity": "urgent" if _is_alerting(zone_id) else "advisory"},
        )
        return _record_proposal(proposal)

    async def propose_marshals(self, zone_id: str, count: int) -> CopilotProposal:
        name = state.twin.zone(zone_id).name if zone_id in state.twin.zones else zone_id
        proposal = CopilotProposal(
            kind="marshals",
            zone_id=zone_id,
            summary=f"Send {count} marshals to {name}",
            endpoint="/v1/tasks",
            payload={"zone_id": zone_id, "instruction": f"Send {count} marshals to {name}",
                     "reason": "Proposed by the Command copilot", "urgency": "urgent"},
        )
        return _record_proposal(proposal)


def _is_alerting(zone_id: str) -> bool:
    return any(a.zone_id == zone_id for a in state.pipeline.alerts.active)


def _record_proposal(proposal: CopilotProposal) -> CopilotProposal:
    """Store it and chain it. The ledger's job here is to make the two halves
    of PRD §8.1's approval gate legible after the fact: a `copilot_proposed`
    entry followed by whatever the operator did, or did not do, about it."""
    state.pipeline.proposals.add(proposal)
    state.pipeline.ledger.append(
        actor="copilot",
        event_type="copilot_proposed",
        payload={"proposal_id": proposal.id, "kind": proposal.kind,
                 "zone_id": proposal.zone_id, "summary": proposal.summary},
    )
    return proposal


@app.post("/v1/copilot/message")
async def copilot_message(body: CopilotMessage) -> StreamingResponse:
    """One copilot turn, streamed as Server-Sent Events (PRD §11.3).

    Event types: `text` and `thinking` deltas, `tool_use` and `tool_result`
    for the visible trace, `proposal` when the copilot asks for something to
    be approved, `done` with token usage, `error`. The trace is not
    decoration — PRD §17's R6 is "copilot hallucinates metrics", and the
    mitigation is a prompt rule *plus* an audience able to watch it read real
    state.
    """
    # Validation first: a malformed request is malformed whether or not the
    # AI layer happens to be configured, and answering it 503 would send an
    # operator hunting for a missing key over a typo'd zone id.
    if body.zone_id is not None:
        _require_zone(body.zone_id, 422)
    _require_ai()
    situation = _situation(body.zone_id)
    proposals = state.pipeline.proposals

    async def frames():
        async for event in state.copilot.stream(body, _LiveContext(), situation=situation):
            yield sse(event, proposals)

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


def _situation(zone_id: str | None) -> str:
    """The volatile half of the prompt — passed as a separate system block
    *after* the cached venue brief so it cannot invalidate the cache."""
    parts = [
        f"Scenario clock: t = {state.engine.state.t_min:.1f} min of "
        f"{state.engine.scenario.duration_min:.0f} ({state.sim.status_message().state}).",
    ]
    if zone_id:
        parts.append(f"The operator currently has {state.twin.zone(zone_id).name} ({zone_id}) open on screen.")
    alerts = state.pipeline.alerts.active
    if alerts:
        parts.append(
            "Open alerts: "
            + "; ".join(f"{a.zone_id} {a.level} CRS {a.crs:.0f}" for a in sorted(alerts, key=lambda a: -a.crs))
            + ". Fetch the details before discussing them."
        )
    else:
        parts.append("No alerts are open.")
    return " ".join(parts)


@app.get("/v1/copilot/proposals", response_model=list[CopilotProposal])
def list_proposals() -> list[CopilotProposal]:
    return state.pipeline.proposals.list()


# ---------------------------------------------------------------------------
# Multilingual broadcast (PRD §8.2, §11.3)
#
# Two endpoints, not the one PRD §11.3 lists, because §8.2 requires every
# generated broadcast to be operator-approved before send and a single
# generate-and-send call has no moment where that approval fits.
# ---------------------------------------------------------------------------


@app.post("/v1/broadcast/draft", response_model=BroadcastDraft)
async def draft_broadcast(body: BroadcastDraftRequest) -> BroadcastDraft:
    """Generate a multilingual announcement. Sends nothing."""
    for zone_id in body.zone_ids:
        _require_zone(zone_id, 422)
    _require_ai()
    try:
        draft = await ai_broadcast.generate(
            state.ai, state.twin, state.cfg,
            zone_ids=body.zone_ids, intent=body.intent, severity=body.severity,
            situation=_situation(body.zone_ids[0]),
        )
    except AIUnavailable as exc:
        raise HTTPException(503, str(exc)) from exc
    state.pipeline.ledger.append(
        actor="system",
        event_type="broadcast_drafted",
        payload={"zone_ids": body.zone_ids, "severity": draft.severity,
                 "languages": sorted(draft.languages), "intent": body.intent},
    )
    return draft


@app.post("/v1/broadcast", response_model=Broadcast)
async def send_broadcast(body: BroadcastSendRequest) -> Broadcast:
    """Send an approved announcement (PRD §11.3).

    Takes the *content*, not a prompt: whatever an operator approved on screen
    is exactly what goes out, including any edit they made to it. There is no
    path here that generates and sends in one step.
    """
    for zone_id in body.zone_ids:
        _require_zone(zone_id, 422)
    occupancy = sum(state.pipeline.store.latest[z].occupancy for z in body.zone_ids)
    broadcast = Broadcast(
        zone_ids=body.zone_ids,
        severity=body.severity,
        languages=body.languages,
        sms_short=body.sms_short,
        pa_script=body.pa_script,
        approved_by=body.approved_by,
        recipients_est=int(occupancy * state.cfg.mesh.penetration),
    )
    state.pipeline.interventions.broadcasts.append(broadcast)
    state.pipeline.ledger.append(
        actor=body.approved_by,
        event_type="broadcast_sent",
        payload={"broadcast_id": broadcast.id, "zone_ids": broadcast.zone_ids,
                 "severity": broadcast.severity, "languages": sorted(broadcast.languages),
                 "draft_id": body.draft_id, "recipients_est": broadcast.recipients_est},
    )
    logger.info("BROADCAST %s by %s — %d languages, ~%d devices",
                ",".join(broadcast.zone_ids), body.approved_by, len(broadcast.languages), broadcast.recipients_est)
    await state.manager.broadcast(BroadcastMessage(broadcast=broadcast))
    return broadcast


# ---------------------------------------------------------------------------
# After-action report (PRD §8.4, §11.3)
# ---------------------------------------------------------------------------


@app.get("/v1/reports/after-action/{incident_id}")
async def after_action_report(incident_id: str) -> StreamingResponse:
    """Generate an after-action report, streamed as plain text (PRD §8.4).

    `incident_id` is an **alert id** — an alert is what "an incident" means
    operationally: one zone's escalation, with a beginning, a set of drivers,
    the decisions taken about it and an end. The literal `event` generates the
    report for the whole scenario, which is what §8.4's content list actually
    describes. Both are accepted because both are useful and the PRD's path
    parameter names only the first.
    """
    data = _report_data(incident_id)
    if data is None:
        raise HTTPException(404, f"Unknown alert '{incident_id}' — pass an alert id, or 'event'")
    _require_ai()
    subject = "the whole event" if incident_id == "event" else f"the incident at {data.get('zone_name', incident_id)}"
    title = ai_reports.report_title(incident_id, data)
    sim_t_min = round(state.engine.state.t_min, 2)

    async def chunks():
        collected: list[str] = []
        try:
            async for chunk in ai_reports.stream_report(state.ai, subject, data):
                collected.append(chunk)
                yield chunk
        except AIUnavailable as exc:
            yield "\n\n> Report generation stopped: " + str(exc) + "\n"
            return
        report = AfterActionReport(subject=incident_id, title=title, markdown="".join(collected), sim_t_min=sim_t_min)
        state.pipeline.reports[incident_id] = report
        state.pipeline.ledger.append(
            actor="system",
            event_type="report_generated",
            payload={"report_id": report.id, "subject": incident_id, "chars": len(report.markdown)},
        )

    return StreamingResponse(chunks(), media_type="text/markdown; charset=utf-8",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.get("/v1/reports", response_model=list[AfterActionReport])
def list_reports() -> list[AfterActionReport]:
    return sorted(state.pipeline.reports.values(), key=lambda r: r.generated_at, reverse=True)


def _report_data(subject: str) -> dict | None:
    """Everything the report is allowed to be written from.

    Assembled here rather than fetched by the model, because a report is not a
    conversation: it must be reproducible from a fixed record, and every
    figure in it must be one the system actually measured.
    """
    pipeline = state.pipeline
    alerts = pipeline.alerts.all_alerts()
    if subject != "event":
        alert = next((a for a in alerts if a.id == subject), None)
        if alert is None:
            return None
        alerts = [alert]
        zone_ids = [alert.zone_id]
    else:
        zone_ids = sorted({a.zone_id for a in alerts}) or list(pipeline.store.zone_ids)

    interventions = [i for i in pipeline.interventions.store.list() if subject == "event" or i.zone_id in zone_ids]
    return {
        "scenario": state.sim.scenario_name,
        "sim_t_min_now": round(state.engine.state.t_min, 2),
        "duration_min": state.engine.scenario.duration_min,
        "zone_name": state.twin.zone(zone_ids[0]).name if zone_ids else None,
        "zone_id": zone_ids[0] if zone_ids else None,
        "alerts": [a.model_dump(mode="json") for a in alerts],
        "zones_now": [
            state.pipeline.store.latest[z].model_dump(mode="json", exclude={"ts"})
            for z in zone_ids if z in pipeline.store.latest
        ],
        "interventions": [
            {
                **i.model_dump(mode="json", exclude={"baseline": {"trajectory"}, "predicted": {"trajectory"},
                                                     "actual": True}),
                "actual_samples": [p.model_dump(mode="json") for p in i.actual[::5]],
            }
            for i in interventions
        ],
        "incident_clusters": pipeline.incidents.clusters(),
        "incidents": [i.model_dump(mode="json") for i in pipeline.incidents.list()],
        "broadcasts": [b.model_dump(mode="json") for b in pipeline.interventions.broadcasts],
        "privacy": {
            "k_anonymity": state.cfg.privacy.k_anonymity,
            "dp_epsilon": state.cfg.privacy.dp_epsilon,
            "suppressed_zones": pipeline.mesh_adapter.status.suppressed_zones,
        },
        "ledger_entries": len(pipeline.ledger.entries),
        "ledger_intact": pipeline.ledger.verify()[0],
    }


# ---------------------------------------------------------------------------
# Audit ledger (PRD §11.5, §12.1) — hash-chained, append-only.
# ---------------------------------------------------------------------------


@app.get("/v1/audit", response_model=list[AuditEntry])
def get_audit(
    from_: datetime | None = Query(default=None, alias="from"),
    to: datetime | None = Query(default=None),
) -> list[AuditEntry]:
    """PRD §11.3's `GET /v1/audit?from=&to=`. The window is inclusive and on
    **wall-clock** time, not simulated time — an audit trail's question is
    "when, in the real world, did an operator see and act on this" (see
    app/ledger.py). Naive datetimes are read as UTC rather than rejected, so
    `?from=2026-08-20T09:00:00` behaves the way whoever typed it meant."""
    entries = state.pipeline.ledger.entries
    if from_ is not None:
        entries = [e for e in entries if e.ts >= _as_utc(from_)]
    if to is not None:
        entries = [e for e in entries if e.ts <= _as_utc(to)]
    return entries


def _as_utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


@app.get("/v1/audit/verify")
def verify_audit() -> dict:
    intact, entries = state.pipeline.ledger.verify()
    return {"intact": intact, "entries": entries}


# ---------------------------------------------------------------------------
# Simulator control (PRD §11.3)
# ---------------------------------------------------------------------------


class SimControlRequest(BaseModel):
    action: Literal["start", "pause", "seek", "speed", "reset"]
    t_min: float | None = Field(default=None, ge=0)
    speed: float | None = Field(default=None, ge=1, le=16)


@app.post("/v1/sim/control")
async def sim_control(req: SimControlRequest) -> SimMessage:
    if req.action == "start":
        await state.sim.start()
    elif req.action == "pause":
        await state.sim.pause()
    elif req.action == "reset":
        await state.sim.reset()
    elif req.action == "seek":
        if req.t_min is None:
            raise HTTPException(422, "seek requires t_min")
        events = await state.sim.seek(req.t_min)
        _audit_alert_events(events)  # the ledger gets the full history a live run would have produced
        await state.manager.broadcast(TickMessage(zones=list(state.pipeline.store.latest.values())))
        # Replay the seek's alert history as the current picture, not as a
        # burst of every open/close that happened along the way — and offer
        # the same interventions a live run would have offered when those
        # alerts opened. Scrubbing to the moment of the crush is *the* demo
        # control (PRD §11.3); landing on a red corridor with an empty
        # recommendations panel would make the headline feature look like it
        # only works if you sit through the whole scenario.
        for alert in state.pipeline.alerts.active:
            await state.manager.broadcast(AlertMessage(event="opened", alert=alert))
        for zone_id in dict.fromkeys(a.zone_id for a in state.pipeline.alerts.active):
            await _push_recommendations(zone_id)
    elif req.action == "speed":
        if req.speed is None:
            raise HTTPException(422, "speed requires speed")
        await state.sim.set_speed(req.speed)

    msg = state.sim.status_message()
    await state.manager.broadcast(msg)
    return msg


@app.get("/v1/sim/status", response_model=SimMessage)
def sim_status() -> SimMessage:
    return state.sim.status_message()


# ---------------------------------------------------------------------------
# Live stream (PRD §11.4)
# ---------------------------------------------------------------------------


@app.websocket("/v1/stream")
async def stream(ws: WebSocket) -> None:
    await state.manager.connect(ws)
    try:
        # Prime the new client with current state so it doesn't wait for
        # the next tick to render anything.
        await ws.send_text(TickMessage(zones=list(state.pipeline.store.latest.values())).model_dump_json())
        for alert in state.pipeline.alerts.active:
            await ws.send_text(AlertMessage(event="opened", alert=alert).model_dump_json())
        # ...including the options already computed for those alerts. The
        # sweep is ~0.2 s of CPU and its result is cached per zone, so
        # replaying it costs nothing — whereas a dashboard that joined after
        # the alert opened would otherwise show a red corridor with an empty
        # recommendations panel, and the only way back would be to ask the
        # server to run twenty-odd counterfactuals it has already run.
        for zone_id in dict.fromkeys(a.zone_id for a in state.pipeline.alerts.active):
            offered = state.pipeline.interventions.last_recommendations(zone_id)
            if offered is not None:
                await ws.send_text(RecommendationMessage.of(offered).model_dump_json())
        await ws.send_text(state.sim.status_message().model_dump_json())
        while True:
            await ws.receive_text()  # clients don't send anything; detects disconnect
    except WebSocketDisconnect:
        pass
    finally:
        state.manager.disconnect(ws)


@app.get("/healthz")
def healthz() -> dict:
    return {"ok": True, "venue": state.twin.venue.venue_id}
