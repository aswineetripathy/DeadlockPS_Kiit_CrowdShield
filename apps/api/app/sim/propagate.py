"""
CTM forward propagation — Time-To-Critical estimator 2 (PRD §6.5).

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

Two deliberate properties:

- **The forecast knows only the present.** Scenario events scheduled in the
  future are not applied — the barricade collapse at t=21 is not something a
  real operator's system could see coming, and pretending otherwise would
  make the measured lead time a lie.
- **It runs on a coarser step than the live sim** (10 s rather than 2 s), so
  a 15-minute horizon costs 90 CTM steps instead of 450. PRD §7.2 sanctions
  exactly this trade, and Phase 5's counterfactual sweep needs the headroom.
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

from app.config import Config
from app.risk import Kinematics, ZoneForecast, score
from app.schemas import ArrivalStep, Scenario
from app.sim.engine import CTMEngine
from app.twin import Twin


class TwinPropagator:
    """Implements the `Forecaster` protocol in app/risk.py."""

    def __init__(self, live_twin: Twin, live_engine: CTMEngine, cfg: Config):
        self.live_twin = live_twin
        self.live_engine = live_engine
        self.cfg = cfg

        # A private venue the forecast is free to mutate. Built once: cloning
        # rebuilds a NetworkX graph, which is far too expensive to redo every
        # few ticks, and only edge/gate *state* ever needs re-syncing.
        self.twin = live_twin.clone()
        self.dt = cfg.simulation.forecast_tick_seconds
        self.horizon_min = cfg.simulation.horizon_minutes
        self.steps = max(1, round(self.horizon_min * 60 / self.dt))
        self.orange_bound = cfg.levels.boundaries()[1]
        self.persistence = max(1, cfg.alerting.persistence_ticks)
        # Window of projected densities backing the in-forecast rho-dot.
        self._roc_window = max(2, round(cfg.risk.density_regression_seconds / self.dt) + 1)

        self.engine = CTMEngine(self.twin, _idle_scenario(self.horizon_min), tick_seconds=self.dt)
        # Measured rho-dot per zone, pushed in by the risk engine each tick.
        self._roc: dict[str, float] = {}

    def forecast(self) -> dict[str, ZoneForecast]:
        self.twin.sync_configuration_from(self.live_twin)
        self.engine.set_scenario(self._held_scenario())
        self.engine.seed(self.live_engine.state.occupancy, t_min=0.0)

        zone_ids = self.twin.zone_ids()
        # Fixed for the whole projection: nothing reconfigures the venue
        # mid-forecast, by construction.
        configured_kappa = self.twin.counterflow_map()
        # Back-extrapolate each zone's recent density from its live rate of
        # change, so the projection's own rho-dot is continuous with the
        # measured one at t=0 instead of starting flat.
        history: dict[str, deque[float]] = {}
        for zid in zone_ids:
            rho = self._live_density(zid)
            roc = self._live_roc(zid)
            back = [max(0.0, rho - roc * (k * self.dt / 60.0)) for k in range(self._roc_window - 1, 0, -1)]
            history[zid] = deque(back + [rho], maxlen=self._roc_window)

        crossing: dict[str, float | None] = {zid: None for zid in zone_ids}
        crossing_drivers: dict[str, dict[str, float]] = {zid: {} for zid in zone_ids}
        peak: dict[str, tuple[float, float, dict[str, float]]] = {zid: (0.0, 0.0, {}) for zid in zone_ids}
        recent: dict[str, deque[float]] = {zid: deque(maxlen=self.persistence) for zid in zone_ids}
        trajectory: dict[str, list[tuple[float, float, float]]] = {zid: [] for zid in zone_ids}

        for step in range(1, self.steps + 1):
            t_min = step * self.dt / 60.0
            ticks = self.engine.step()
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
                window = recent[zid]
                window.append(result.crs)
                if len(window) < self.persistence:
                    continue
                sustained = min(window)
                trajectory[zid].append((t_min, sustained, result.pressure))

                if sustained > peak[zid][0]:
                    peak[zid] = (sustained, t_min, result.drivers)
                if crossing[zid] is None and sustained > self.orange_bound:
                    crossing[zid] = t_min
                    crossing_drivers[zid] = result.drivers

        return {
            zid: ZoneForecast(
                ttc_min=crossing[zid],
                peak_crs=peak[zid][0],
                peak_at_min=peak[zid][1],
                drivers_at_crossing=crossing_drivers[zid] or peak[zid][2],
                trajectory=trajectory[zid],
            )
            for zid in zone_ids
        }

    # -- Helpers -----------------------------------------------------------

    def _held_scenario(self) -> Scenario:
        """Current arrival rates, held flat for the horizon, no future events.
        `population` is unused by the CTM and is a required field only on the
        authored-scenario contract."""
        rates = self.live_engine.current_arrival_rates()
        return Scenario(
            name="forecast",
            duration_min=self.horizon_min,
            population=1,
            arrival_profile=[ArrivalStep(t_min=0.0, gate=g, rate_pps=r) for g, r in rates.items() if r > 0],
            events=[],
        )

    def _live_density(self, zone_id: str) -> float:
        pops = self.live_engine.state.occupancy.get(zone_id, {})
        return sum(pops.values()) / self.live_twin.zone(zone_id).area_m2

    def _live_roc(self, zone_id: str) -> float:
        return self._roc.get(zone_id, 0.0)

    def set_measured_roc(self, roc: dict[str, float]) -> None:
        """The risk engine's measured rho-dot per zone, used only to seed the
        projection's own trend window so it is continuous with reality at
        t=0 rather than starting from a flat trend."""
        self._roc = dict(roc)


def _idle_scenario(duration_min: float) -> Scenario:
    return Scenario(name="forecast", duration_min=duration_min, population=1, arrival_profile=[], events=[])
