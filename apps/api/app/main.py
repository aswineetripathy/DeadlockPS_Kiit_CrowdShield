"""
CrowdShield Core — FastAPI app. Phase 0/1 scope: serves the twin, fuses and
streams live zone state over WebSocket, and drives/controls the CTM
simulator (PRD §11.1, §11.3, §11.4). Risk scoring, alerting, fusion across
multiple real sensor lanes, interventions, and the AI layer are later phases
and are not implemented here.
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal

from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from pydantic import BaseModel, Field

from app.schemas import ObservationBatch, SimMessage, TickMessage, TwinVenue, ZoneState
from app.sim.engine import CTMEngine, TICK_SECONDS
from app.sim.loader import load_scenario
from app.store import Store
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
    always advances TICK_SECONDS of simulated time (that's what the CTM's
    capacity math is calibrated against — see engine.py); speed instead
    changes how often, in real time, we call step(). At speed=1 the sim
    advances in lockstep with the wall clock; at speed=8 it advances 8x
    faster than the wall clock.
    """

    def __init__(self, engine: CTMEngine, store: Store, manager: ConnectionManager):
        self.engine = engine
        self.store = store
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

    async def seek(self, t_min: float) -> None:
        """Deterministic fast-forward from t=0 — the simulation is a pure
        function of elapsed ticks, so this always lands on the exact same
        state a live run would have reached, and it's fast (sub-50ms even
        for the full 45-minute scenario, per the timing check in Phase 1)."""
        async with self._lock:
            self.engine.reset()
            self.store.clear()
            target = max(0.0, t_min)
            while self.engine.state.t_min < target:
                ticks = self.engine.step()
            if self.engine.state.t_min > 0:
                self.store.ingest_observations(self.engine.to_observations(ticks))
                self.store.flush_tick()

    async def reset(self) -> None:
        async with self._lock:
            self.engine.reset()
            self.store.clear()
            self.running = False
            self.speed = 1.0

    async def tick_once(self) -> list[ZoneState]:
        async with self._lock:
            ticks = self.engine.step()
            self.store.ingest_observations(self.engine.to_observations(ticks))
            return self.store.flush_tick()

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

    twin: Twin
    engine: CTMEngine
    store: Store
    manager: ConnectionManager
    sim: SimController


state = App()


@asynccontextmanager
async def lifespan(app: FastAPI):
    state.twin = Twin.load(TWIN_PATH)
    scenario = load_scenario(DEFAULT_SCENARIO_PATH, state.twin)
    state.engine = CTMEngine(state.twin, scenario)
    state.store = Store(state.twin.zone_ids())
    state.manager = ConnectionManager()
    state.sim = SimController(state.engine, state.store, state.manager)
    logger.info("Loaded %s", state.twin.summary())
    logger.info("Loaded scenario '%s'", scenario.name)

    task = asyncio.create_task(_tick_loop())
    yield
    task.cancel()


async def _tick_loop() -> None:
    """Background driver: when running, advances the sim and broadcasts a
    TickMessage every TICK_SECONDS of *simulated* time, paced by `speed`."""
    try:
        while True:
            if state.sim.running and state.engine.state.t_min >= state.engine.scenario.duration_min:
                state.sim.running = False
            if state.sim.running:
                zones = await state.sim.tick_once()
                await state.manager.broadcast(TickMessage(zones=zones))
                await state.manager.broadcast(state.sim.status_message())
                await asyncio.sleep(TICK_SECONDS / state.sim.speed)
            else:
                await asyncio.sleep(0.2)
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
    return list(state.store.latest.values())


@app.get("/v1/zones/{zone_id}", response_model=ZoneState)
def get_zone(zone_id: str) -> ZoneState:
    if zone_id not in state.store.latest:
        raise HTTPException(404, f"Unknown zone '{zone_id}'")
    return state.store.latest[zone_id]


@app.get("/v1/zones/{zone_id}/history", response_model=list[ZoneState])
def get_zone_history(zone_id: str, limit: int = 300) -> list[ZoneState]:
    if zone_id not in state.store.latest:
        raise HTTPException(404, f"Unknown zone '{zone_id}'")
    return state.store.history_window(zone_id, n=limit)


@app.post("/v1/observations")
async def post_observations(batch: ObservationBatch) -> dict:
    """The one ingest door every sensing lane uses (PRD §5.1). In Phase 1
    only the simulator's internal loop calls the equivalent in-process path;
    this HTTP door exists now so Phase 3's real lanes (mesh, vision) need no
    contract change to start posting here."""
    unknown = [o.zone_id for o in batch.observations if o.zone_id not in state.store.zone_ids]
    if unknown:
        raise HTTPException(422, f"Unknown zone_id(s): {sorted(set(unknown))}")
    state.store.ingest_observations(batch.observations)
    return {"accepted": len(batch.observations)}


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
        await state.sim.seek(req.t_min)
        await state.manager.broadcast(TickMessage(zones=list(state.store.latest.values())))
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
        await ws.send_text(TickMessage(zones=list(state.store.latest.values())).model_dump_json())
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
