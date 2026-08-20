"""
The tick path: raw sensing in, scored zone state and alert events out.

Every sensing lane — simulator, phone mesh, vision edge, manual report —
arrives at `Store.ingest_observations`, and everything downstream of that is
this one ordered sequence:

    fuse  ->  score (risk engine)  ->  gate (alert engine)  ->  publish

`process()` is that sequence, taking already-built Observations — the
primitive tests use to drive the risk/alert engines directly and
deterministically, sim-lane-only, exactly as Phase 2 left it.

`process_tick()` is what the live server and the replay tool actually call.
It wraps `process()` with the two additional lanes PRD §5 adds: when
`cfg.sensing.synthetic_lanes` is set, it synthesises phone-mesh reports and
camera frames from the simulator's own ground truth (see
`app/sim/mesh_swarm.py` and `app/vision/synthetic.py`) and runs them through
the *real* privacy gate and the *real* detection/flow pipeline before folding
their Observations in alongside the simulator's own — so a scenario replayed
through `process_tick` is fed by all three lanes at once, the way the Phase 3
exit gate describes. A real deployment sets that flag false; `process_tick`
then generates nothing and only fuses whatever `POST /v1/mesh/reports` and
`POST /v1/observations` actually receive.

**`ts` is derived from simulated time, not wall-clock time.** Every synthetic
lane reasons about elapsed *simulated* seconds: `VisionWorker` divides a
frame-to-frame pixel displacement by `dt` to get a floor-plane velocity;
`MeshAdapter`/`MeshSwarm` age reports out of a 30 s window and gate a phone's
next report on a 12 s cadence. Real elapsed time only equals simulated
elapsed time at exactly `speed=1` with no seek in flight — during a fast
`/v1/sim/control` seek (many ticks with no sleep between them) or any
`speed>1` playback, real time lags simulated time arbitrarily, which as
wall-clock `ts` divides vision's velocity by a near-zero `dt` (spurious,
enormous speed/pressure readings) and starves the mesh window of any aging
at all (Lane A's own version of the same bug, fixed by giving `MeshSwarm`
persistent phone identity — see that module's docstring — but only exact
when `ts` itself advances in simulated lockstep too). Deriving `ts` from
`self.engine.state.t_min` instead makes consecutive ticks exactly
`tick_seconds` apart regardless of how fast the process actually runs them —
which is also what makes `seek()`'s "deterministic fast-forward" claim true
rather than aspirational.
"""

from __future__ import annotations

import math
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path

from app.alerting import AlertEngine, AlertEvent
from app.config import REPO_ROOT, Config
from app.ai.copilot import ProposalStore
from app.incidents import IncidentStore
from app.interventions import InterventionEngine
from app.ledger import Ledger
from app.marshals import MarshalRoster
from app.mesh import MeshAdapter
from app.risk import RiskEngine
from app.schemas import AfterActionReport, Observation, ZoneState
from app.sim.engine import CTMEngine, ZoneTick
from app.sim.mesh_swarm import MeshSwarm
from app.sim.propagate import TwinPropagator
from app.store import Store
from app.tasks import TaskStore
from app.twin import Twin
from app.vision.detect import BlobDetector
from app.vision.flow import FlowEngine
from app.vision.homography import Homography
from app.vision.synthetic import SyntheticCameraSource
from app.vision.worker import VisionWorker

CALIB_DIR = REPO_ROOT / "data" / "calib"

# A fixed epoch, not "now" — see the module docstring's "`ts` is derived from
# simulated time" section. Only its distance from itself (t_min minutes later)
# is ever used; the literal date is arbitrary.
SIM_CLOCK_EPOCH = datetime(2026, 1, 1, tzinfo=timezone.utc)


@dataclass
class TickResult:
    zones: list[ZoneState]
    alert_events: list[AlertEvent] = field(default_factory=list)
    duration_ms: float = 0.0


@dataclass
class _SyntheticCamera:
    """One camera's paired synthetic source and processing worker — kept
    together because a source's rendered frame only ever feeds its own
    worker."""

    source: SyntheticCameraSource
    worker: VisionWorker


class Pipeline:
    """Owns the store, risk engine, alert engine, and — when synthetic
    sensing is enabled — the mesh and vision adapters, as one unit: their
    state has to be reset together, or a simulator seek that cleared fused
    state but left a stale open alert, a half-built density trend, or a
    frame-diff worker holding a pre-seek frame behind would make the replay
    silently disagree with the live run."""

    def __init__(self, twin: Twin, engine: CTMEngine, cfg: Config):
        self.cfg = cfg
        self.twin = twin
        self.engine = engine
        self.store = Store(twin.zone_ids(), cfg.fusion, cfg.simulation.tick_seconds)
        self.propagator = TwinPropagator(twin, engine, cfg)
        self.risk = RiskEngine(twin, cfg, forecaster=self.propagator)
        self.alerts = AlertEngine(cfg)
        # Governance state (PRD §11.5, §10.1) — reset alongside the sim-tick-
        # coupled state above so a rehearsal seek doesn't leave duplicate
        # "alert opened" entries from a discarded timeline in the ledger. A
        # real deployment never calls reset(), so this is purely
        # demo-rehearsal hygiene, not a stand-in for the PRD's 1-year ledger
        # retention policy.
        self.ledger = Ledger()
        self.incidents = IncidentStore(cfg.ai.incidents)
        self.tasks = TaskStore()
        # PRD §10.2's roster. Shift-scoped like everything else here: a
        # marshal marked present in a timeline the operator just scrubbed
        # away is worse than an empty roster, because it looks like coverage.
        self.marshals = MarshalRoster()
        # AI-layer state that belongs to *this replay* (PRD §8): what the
        # copilot has put in front of an operator, and the reports written
        # about what happened. Reset with everything else, for the same reason
        # everything else is: a rehearsal that kept a proposal from a
        # discarded timeline would be offering to act on a venue that no
        # longer exists.
        self.proposals = ProposalStore()
        self.reports: dict[str, AfterActionReport] = {}
        # The counterfactual engine (PRD §7) keeps its own projector, so a
        # sweep can never leave the live forecast's scratch twin half-
        # reconfigured, and writes straight to the ledger — an approved
        # action that was not recorded is the one thing an inquiry cannot
        # forgive.
        self.interventions = InterventionEngine(twin, engine, cfg, self.tasks, self.ledger)

        self.mesh_swarm = MeshSwarm(cfg.mesh, id_rotation_minutes=cfg.privacy.id_rotation_minutes)
        self.mesh_adapter = MeshAdapter(cfg=cfg.mesh, k_anonymity=cfg.privacy.k_anonymity, dp_epsilon=cfg.privacy.dp_epsilon)
        self._area_by_zone = {zid: twin.zone(zid).area_m2 for zid in twin.zone_ids()}

        self._cameras: list[_SyntheticCamera] = []
        if cfg.sensing.synthetic_lanes:
            self._cameras = _load_synthetic_cameras(CALIB_DIR, twin, cfg)

    def reset(self) -> None:
        self.store.clear()
        self.risk.reset()
        self.alerts.reset()
        self.mesh_adapter.reset()
        self.mesh_swarm.reset()
        self.ledger.reset()
        self.incidents.reset()
        self.tasks.reset()
        self.marshals.reset()
        self.interventions.reset()
        self.proposals.reset()
        self.reports.clear()
        for camera in self._cameras:
            camera.source.reset()
            camera.worker.reset()

    def process_tick(self, ticks: dict[str, ZoneTick], ts: datetime | None = None) -> TickResult:
        """One simulator tick's worth of raw CTM output, converted into every
        lane's Observations and run through the full pipeline. This is the
        entry point `main.py`'s tick loop and `scripts/replay.py` use.

        `ts` defaults to the simulator's own elapsed time, not wall-clock —
        see the module docstring."""
        ts = ts or SIM_CLOCK_EPOCH + timedelta(seconds=self.engine.state.t_min * 60.0)
        observations = list(self.engine.to_observations(ticks))
        # The manual lane (PRD §8.3): a corroborated cluster of citizen
        # surge reports, through the same door as every calibrated sensor.
        # Unconditional on `synthetic_lanes` — these are real reports from
        # real people, not something this process synthesised.
        observations += self.incidents.manual_observations(ts, self.engine.state.t_min)

        if self.cfg.sensing.synthetic_lanes:
            reports = self.mesh_swarm.generate(ticks, ts)
            self.mesh_adapter.ingest(reports)
            observations += self.mesh_adapter.aggregate(self.twin.zone_ids(), ts, self._area_by_zone)

            for camera in self._cameras:
                zt = ticks.get(camera.source.zone_id)
                if zt is None:
                    continue
                frame = camera.source.render(zt, self.engine.tick_seconds)
                observations += camera.worker.process_frame(frame, ts)

        return self.process(observations, ts)

    def process(self, observations: list[Observation], ts: datetime | None = None) -> TickResult:
        started = time.perf_counter()
        self.store.ingest_observations(observations)
        zones = self.store.fuse_pending(ts or datetime.now(timezone.utc))
        zones = self.risk.score_tick(zones)
        # Feed the measured rates back so the next projection's trend window
        # starts continuous with reality rather than flat — both projectors,
        # the live forecast's and the counterfactual sweep's, since a
        # counterfactual is only comparable to the forecast if it starts from
        # the same trend.
        roc = {z.zone_id: z.density_roc for z in zones}
        self.propagator.set_measured_roc(roc)
        self.interventions.set_measured_roc(roc)
        events = self.alerts.evaluate(
            zones,
            {z.zone_id: f for z in zones if (f := self.risk.forecast_for(z.zone_id)) is not None},
            sim_t_min=self.engine.state.t_min,
        )
        self.store.commit(zones)
        # PRD §7.4's closing beat: what actually happened after an approved
        # action, sampled on the same cadence as the curve it was predicted
        # against so the two overlay point for point.
        if self.risk.tick_index % self.cfg.simulation.forecast_refresh_ticks == 0:
            self.interventions.store.record_actual(
                {z.zone_id: (z.crs, z.pressure) for z in zones},
                sim_t_min=self.engine.state.t_min,
                horizon_min=self.cfg.simulation.horizon_minutes,
            )
        return TickResult(zones=zones, alert_events=events, duration_ms=(time.perf_counter() - started) * 1000)


def _load_synthetic_cameras(calib_dir: Path, twin: Twin, cfg: Config) -> list[_SyntheticCamera]:
    """One (source, worker) pair per calibrated camera whose calibration
    covers exactly one zone. Multi-zone synthetic driving isn't implemented
    (see app/vision/synthetic.py's docstring) — a multi-zone calibration is
    skipped for synthetic purposes, though `VisionWorker` itself handles
    multi-zone cameras correctly for real ingest via `POST /v1/observations`."""
    cameras: list[_SyntheticCamera] = []
    for path in sorted(calib_dir.glob("*.homography.json")):
        homography = Homography.load(path)
        if len(homography.calibration.zone_ids) != 1:
            continue
        zone_id = homography.calibration.zone_ids[0]

        scale = homography.local_area_scale_m2_per_px2(twin.zone_centroid_m(zone_id))
        person_area_px = cfg.vision.blob_detector.person_footprint_m2 / scale
        person_radius_px = math.sqrt(person_area_px / math.pi)

        flow_engine = FlowEngine(homography, cfg.vision.farneback)
        detector = BlobDetector(person_area_px=person_area_px, cfg=cfg.vision.blob_detector)
        worker = VisionWorker(homography=homography, flow_engine=flow_engine, detector=detector, twin=twin, cfg=cfg.vision)
        source = SyntheticCameraSource(homography=homography, twin=twin, zone_id=zone_id, person_radius_px=person_radius_px)
        cameras.append(_SyntheticCamera(source=source, worker=worker))
    return cameras
