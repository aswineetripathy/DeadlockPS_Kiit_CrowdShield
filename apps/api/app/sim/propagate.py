"""
CTM forward propagation — Time-To-Critical estimator 2 (PRD §6.5), and the
physics half of the counterfactual intervention engine (PRD §7.2).

Trend extrapolation on a zone's own history can only tell you where that zone
is heading. It cannot know that a bus convoy is unloading at G3 and that those
people reach the East Corridor in four minutes, because that information is
not in the East Corridor's density series — it is in the graph. So the second
estimator runs the venue forward: take the crowd exactly as it stands, freeze
the current gate and edge configuration, hold current arrival rates, and step
the same Cell Transmission Model that drives the simulator through the next
fifteen minutes, scoring every zone at every step with the same risk model.

That is what makes "we will alert you before it happens" a claim about
physics rather than about extrapolation, and it is why the alert gate in
app/alerting.py can fire on a corridor that is still nearly empty.

**One projection, two readers.** `Projector.project()` is also exactly what a
counterfactual is: the same run, from the same instant, with the venue
reconfigured first. `app/interventions.py` supplies a `Reconfiguration` — what
an action does to the twin, to arrival rates, and to where people are
directed — and reads the same `Projection` back. Keeping both on one code
path is not tidiness: PRD §7.2's whole claim is that the predicted effect of
an action is computed by the same physics as the forecast it is compared
against, and a second, parallel projection loop would be the obvious place
for that claim to quietly stop being true.

Three deliberate properties:

- **The projection knows only the present.** Scenario events scheduled in the
  future are not applied — the barricade collapse at t=21 is not something a
  real operator's system could see coming, and pretending otherwise would
  make the measured lead time a lie.
- **It runs on a coarser step than the live sim** (10 s rather than 2 s), so
  a 15-minute horizon costs 90 CTM steps instead of 450. PRD §7.2 sanctions
  exactly this trade, and it is what makes the counterfactual sweep
  interactive: one projection measures at ~8 ms, so twenty-odd candidates
  cost ~0.2 s against PRD §16's 3 s budget.
- **It applies the same persistence standard the live alert gate does.** A
  projected score is only believed once it has held for `persistence_ticks`
  consecutive steps, implemented as a running minimum over that window. Two
  things make this necessary rather than decorative. Divergence is a
  *relative* compression rate, `-(1/rho)(drho/dt)`, so on a nearly empty cell
  a handful of arrivals reads as total compression; and restarting the
  integration on a coarser step puts a one-step transient at the head of every
  projection. Either alone can throw a single 45-CRS spike onto a green
  corridor. Neither survives having to hold for three steps.
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Callable, Optional

from app.config import Config
from app.risk import Kinematics, ZoneForecast, score
from app.schemas import ArrivalStep, Scenario
from app.sim.engine import CTMEngine
from app.twin import Twin


@dataclass(frozen=True)
class Reconfiguration:
    """Everything a set of interventions changes about a projection.

    This is the seam between the two halves of PRD §7: `app/interventions.py`
    owns what each action *means* and builds one of these; this module owns
    what the venue then *does*, and never learns that action types exist.

    `mutate` is applied to the projection's own scratch twin — never to the
    live one — after it has been synced to the venue's current configuration,
    so an action composes with whatever state the venue is actually in.
    """

    mutate: Optional[Callable[[Twin], None]] = None
    arrival_scale: dict[str, float] = field(default_factory=dict)  # gate_id -> multiplier
    inbound_fallbacks: dict[str, list[str]] = field(default_factory=dict)


NO_CHANGE = Reconfiguration()


@dataclass(frozen=True)
class Projection:
    """One scored forward run of the venue.

    `peak_pressure` and `peak_exposed` are venue-wide on purpose. A ranking
    built only on the zone the operator asked about would happily recommend
    closing the corridor's downstream passage — the East Corridor's numbers
    improve beautifully once nobody can enter it, and the crush simply moves
    to the Inner Approach. Venue-wide maxima are what make "this action helps"
    mean "the venue is safer", not "this zone's chart looks better".
    """

    zones: dict[str, ZoneForecast]
    horizon_min: float
    # (minutes ahead, people standing in an Orange-or-worse zone at that step)
    exposure: list[tuple[float, float]] = field(default_factory=list)
    peak_exposed: float = 0.0
    peak_pressure: float = 0.0  # max sustained zone pressure anywhere, any step


class Projector:
    """Owns one scratch twin and one CTM engine, and runs projections on them.

    The scratch twin is cloned once, at construction, from the *pristine*
    venue — before any scenario event or operator action has touched it.
    That matters: `CTMEngine` snapshots its baseline discharge capacities at
    construction (see that class's `_precompute_baseline_discharge`), and a
    clone taken after the barricade closed would treat the closed passage as
    the venue's design, so blocked demand would read as no demand and the
    corridor would project as calm. Per-projection state is re-synced instead
    of re-cloned.
    """

    def __init__(self, live_twin: Twin, live_engine: CTMEngine, cfg: Config):
        self.live_twin = live_twin
        self.live_engine = live_engine
        self.cfg = cfg

        self.twin = live_twin.clone()
        self.dt = cfg.simulation.forecast_tick_seconds
        self.horizon_min = cfg.simulation.horizon_minutes
        self.steps = max(1, round(self.horizon_min * 60 / self.dt))
        self.amber_bound = cfg.levels.boundaries()[1]
        self.persistence = max(1, cfg.alerting.persistence_ticks)
        # Window of projected densities backing the in-projection rho-dot.
        self._roc_window = max(2, round(cfg.risk.density_regression_seconds / self.dt) + 1)

        self.engine = CTMEngine(self.twin, _idle_scenario(self.horizon_min), tick_seconds=self.dt)
        # Measured rho-dot per zone, pushed in by the risk engine each tick.
        self._roc: dict[str, float] = {}

    def set_measured_roc(self, roc: dict[str, float]) -> None:
        """The risk engine's measured rho-dot per zone, used only to seed a
        projection's own trend window so it is continuous with reality at
        t=0 rather than starting from a flat trend."""
        self._roc = dict(roc)

    def project(self, change: Reconfiguration = NO_CHANGE) -> Projection:
        self.twin.sync_configuration_from(self.live_twin)
        if change.mutate is not None:
            change.mutate(self.twin)
        # A projection starts from the venue as it *is*, and that includes
        # where already-approved interventions are directing people. Only
        # syncing edge and gate state would forecast an evacuated corridor
        # as though the evacuation route had never been opened, and would
        # keep an alert open over a crush that can no longer happen.
        # Arrival rates need no equivalent: `current_arrival_rates()` reads
        # through the live engine's own scaling already.
        self.engine.set_inbound_fallbacks(_merge(self.live_engine.inbound_fallbacks, change.inbound_fallbacks))
        self.engine.set_scenario(self._held_scenario(change.arrival_scale))
        self.engine.seed(self.live_engine.state.occupancy, t_min=0.0)

        zone_ids = self.twin.zone_ids()
        # Fixed for the whole projection: nothing reconfigures the venue
        # mid-projection, by construction.
        configured_kappa = self.twin.counterflow_map()
        # Back-extrapolate each zone's recent density from its live rate of
        # change, so the projection's own rho-dot is continuous with the
        # measured one at t=0 instead of starting flat.
        history: dict[str, deque[float]] = {}
        for zid in zone_ids:
            rho = self._live_density(zid)
            roc = self._roc.get(zid, 0.0)
            back = [max(0.0, rho - roc * (k * self.dt / 60.0)) for k in range(self._roc_window - 1, 0, -1)]
            history[zid] = deque(back + [rho], maxlen=self._roc_window)

        crossing: dict[str, float | None] = {zid: None for zid in zone_ids}
        crossing_drivers: dict[str, dict[str, float]] = {zid: {} for zid in zone_ids}
        peak: dict[str, tuple[float, float, dict[str, float]]] = {zid: (0.0, 0.0, {}) for zid in zone_ids}
        peak_pressure: dict[str, float] = {zid: 0.0 for zid in zone_ids}
        recent: dict[str, deque[tuple[float, float]]] = {zid: deque(maxlen=self.persistence) for zid in zone_ids}
        trajectory: dict[str, list[tuple[float, float, float]]] = {zid: [] for zid in zone_ids}
        exposure: list[tuple[float, float]] = []

        for step in range(1, self.steps + 1):
            t_min = step * self.dt / 60.0
            ticks = self.engine.step()
            exposed = 0.0
            for zid, zt in ticks.items():
                hist = history[zid]
                hist.append(zt.density)
                roc = (hist[-1] - hist[0]) / (((len(hist) - 1) * self.dt) / 60.0) if len(hist) > 1 else 0.0
                kappa = max(zt.counterflow, configured_kappa[zid])
                result = score(
                    Kinematics(
                        density=zt.density,
                        speed_var=zt.speed_var,
                        divergence=zt.divergence,
                        counterflow=kappa,
                        density_roc=roc,
                        jostle=zt.motion_mix["jostling"],
                    ),
                    self.cfg,
                )
                # Persistence, as a running minimum: the score credited to this
                # step is the worst of the last `persistence` steps, so nothing
                # shorter-lived than the live gate would accept can register.
                # Pressure is held to the same standard, so the two lines the
                # drill-down draws are filtered identically.
                window = recent[zid]
                window.append((result.crs, result.pressure))
                if len(window) < self.persistence:
                    continue
                sustained = min(c for c, _ in window)
                sustained_p = min(p for _, p in window)
                trajectory[zid].append((t_min, sustained, sustained_p))
                peak_pressure[zid] = max(peak_pressure[zid], sustained_p)

                if sustained > peak[zid][0]:
                    peak[zid] = (sustained, t_min, result.drivers)
                if crossing[zid] is None and sustained > self.amber_bound:
                    crossing[zid] = t_min
                    crossing_drivers[zid] = result.drivers
                if sustained > self.amber_bound:
                    exposed += zt.occupancy_inbound + zt.occupancy_outbound
            if step >= self.persistence:  # every zone's window fills on the same step
                exposure.append((t_min, exposed))

        zones = {
            zid: ZoneForecast(
                ttc_min=crossing[zid],
                peak_crs=peak[zid][0],
                peak_at_min=peak[zid][1],
                drivers_at_crossing=crossing_drivers[zid] or peak[zid][2],
                trajectory=trajectory[zid],
                peak_pressure=peak_pressure[zid],
            )
            for zid in zone_ids
        }
        return Projection(
            zones=zones,
            horizon_min=self.horizon_min,
            exposure=exposure,
            peak_exposed=max((e for _, e in exposure), default=0.0),
            peak_pressure=max(peak_pressure.values(), default=0.0),
        )

    # -- Helpers -----------------------------------------------------------

    def _held_scenario(self, arrival_scale: dict[str, float]) -> Scenario:
        """Current arrival rates, held flat for the horizon, no future events.
        `population` is unused by the CTM and is a required field only on the
        authored-scenario contract."""
        rates = self.live_engine.current_arrival_rates()
        return Scenario(
            name="forecast",
            duration_min=self.horizon_min,
            population=1,
            arrival_profile=[
                ArrivalStep(t_min=0.0, gate=g, rate_pps=r * arrival_scale.get(g, 1.0))
                for g, r in rates.items()
                if r > 0
            ],
            events=[],
        )

    def _live_density(self, zone_id: str) -> float:
        pops = self.live_engine.state.occupancy.get(zone_id, {})
        return sum(pops.values()) / self.live_twin.zone(zone_id).area_m2


class TwinPropagator:
    """The live forecast: `Projector` with nothing reconfigured.

    Implements the `Forecaster` protocol in app/risk.py. It keeps its own
    `Projector` rather than sharing the counterfactual sweep's, so a sweep in
    flight can never leave the live forecast's scratch twin half-reconfigured.
    """

    def __init__(self, live_twin: Twin, live_engine: CTMEngine, cfg: Config):
        self.projector = Projector(live_twin, live_engine, cfg)

    def forecast(self) -> dict[str, ZoneForecast]:
        return self.projector.project().zones

    def set_measured_roc(self, roc: dict[str, float]) -> None:
        self.projector.set_measured_roc(roc)


def _merge(base: dict[str, list[str]], extra: dict[str, list[str]]) -> dict[str, list[str]]:
    """`extra` layered on top of `base`, order-preserving and duplicate-free."""
    merged = {zid: list(dests) for zid, dests in base.items()}
    for zid, dests in extra.items():
        merged.setdefault(zid, [])
        merged[zid] += [d for d in dests if d not in merged[zid]]
    return merged


def _idle_scenario(duration_min: float) -> Scenario:
    return Scenario(name="forecast", duration_min=duration_min, population=1, arrival_profile=[], events=[])
