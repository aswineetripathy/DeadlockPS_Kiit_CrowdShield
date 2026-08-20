"""
Risk engine — the per-zone state vector, the Crush Risk Score, risk levels
with hysteresis, and Time-To-Critical (PRD §6.1-§6.5).

Three ideas carry this module:

1. **Pressure, not density.** `P = rho * sigma^2_v` (Helbing, Johansson &
   Al-Abideen 2007) is the quantity that separates a packed-but-flowing crowd
   from one that is minutes from a crush. Density alone cannot tell them
   apart; this is the system's central technical claim (PRD §6.2).

2. **Every score is decomposed.** `score()` returns the per-factor share of
   the logistic's argument alongside the number, so no operator is ever shown
   an unexplained risk figure — and so an automated recommendation that
   influences a public-safety decision can be audited afterwards.

3. **Everything is measured in ticks, never in wall-clock seconds.** The
   demo replays 45 minutes of scenario at up to 16x, so a rate-of-change
   regressed against `datetime.now()` would read 16x too fast. Every window
   here — the 60 s rho-dot regression, the 5-minute Holt window, the 60 s
   de-escalation hold — is a count of simulator ticks, which makes the risk
   engine's output a pure function of the scenario and identical whether you
   watched it live or scrubbed to it.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Optional, Protocol

from app.config import Config
from app.schemas import RiskLevel, ZoneState
from app.twin import Twin

LEVEL_NAMES: tuple[RiskLevel, ...] = ("green", "amber", "orange", "red", "critical")

# The six CRS factors, in the order PRD §6.3 lists them. Keys match
# `config.yaml`'s `risk.weights` exactly so there is one vocabulary shared by
# the calibration file, the API payload and the UI. `pressure` is the crowd
# *turbulence* term — the dashboard labels it that way for operators.
FACTORS = ("density", "pressure", "compression", "counterflow", "rate", "jostle")


def norm(x: float) -> float:
    """Clamp a ratio to [0, 1]. Every CRS factor is a normalised fraction of
    its own reference constant, so the logistic's argument stays bounded and
    a single runaway input cannot dominate the score."""
    return 0.0 if x < 0.0 else 1.0 if x > 1.0 else x


@dataclass(frozen=True)
class Kinematics:
    """The physical inputs to one CRS evaluation (PRD §6.1)."""

    density: float  # rho, p/m^2
    speed_var: float  # sigma^2_v, (m/s)^2
    divergence: float  # grad.v, s^-1 (negative = compressing)
    counterflow: float  # kappa, 0-1
    density_roc: float  # rho-dot, p/m^2/min
    jostle: float  # J, 0-1


@dataclass(frozen=True)
class RiskScore:
    crs: float
    pressure: float
    drivers: dict[str, float]


def score(kin: Kinematics, cfg: Config) -> RiskScore:
    """The Crush Risk Score: a transparent weighted logistic over five
    normalised, physically meaningful factors plus the mesh's jostle
    fraction (PRD §6.3).

    Weights are hand-set from published crowd-safety literature, not learned.
    With no labelled stampede dataset, a learned model would be fitted to our
    own simulator, which is circular — see docs/RISK_MODEL.md.
    """
    r = cfg.risk
    w = r.weights
    pressure = kin.density * kin.speed_var

    terms = {
        "density": w.density * norm(kin.density / r.rho_crit),
        "pressure": w.pressure * norm(pressure / r.p_crit),
        "compression": w.compression * norm(max(0.0, -kin.divergence) / r.divergence_ref),
        "counterflow": w.counterflow * norm(kin.counterflow),
        "rate": w.rate * norm(kin.density_roc / r.rate_ref),
        "jostle": w.jostle * norm(kin.jostle),
    }
    total = sum(terms.values())
    z = total - r.bias
    crs = 100.0 / (1.0 + math.exp(-z))

    # Each factor's share of what pushed the score up. Sums to 1.0 by
    # construction; empty when nothing is contributing at all (an empty zone
    # has no risk to attribute).
    drivers = {k: v / total for k, v in terms.items()} if total > 1e-12 else {}
    return RiskScore(crs=crs, pressure=pressure, drivers=drivers)


def raw_level(crs: float, cfg: Config) -> int:
    """Level index for a score, ignoring hysteresis. Boundaries are the
    inclusive upper bound of each level (PRD §6.4, Appendix B)."""
    return sum(1 for bound in cfg.levels.boundaries() if crs > bound)


# ---------------------------------------------------------------------------
# Trend estimators
# ---------------------------------------------------------------------------


def least_squares_slope(values: list[float], dt_minutes: float) -> float:
    """Slope of a uniformly-sampled series, per minute. Used for rho-dot over
    a 60 s window (PRD §6.1)."""
    n = len(values)
    if n < 3:
        return 0.0
    mean_x = (n - 1) / 2.0
    mean_y = sum(values) / n
    num = sum((i - mean_x) * (v - mean_y) for i, v in enumerate(values))
    den = sum((i - mean_x) ** 2 for i in range(n))
    return (num / den) / dt_minutes if den else 0.0


@dataclass(frozen=True)
class HoltState:
    """A smoothed level and its per-tick trend."""

    level: float
    trend: float


def holt(values: list[float], alpha: float, beta: float) -> Optional[HoltState]:
    """Holt's linear exponential smoothing (PRD §6.5, estimator 1). Fast,
    always available, and — as the PRD says — weak at turning points, which
    is exactly why the twin propagation runs alongside it."""
    if len(values) < 3:
        return None
    level, trend = values[0], values[1] - values[0]
    for y in values[1:]:
        prev = level
        level = alpha * y + (1 - alpha) * (level + trend)
        trend = beta * (level - prev) + (1 - beta) * trend
    return HoltState(level=level, trend=trend)


# ---------------------------------------------------------------------------
# Forecast contract — implemented by app/sim/propagate.py
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class ZoneForecast:
    """What the CTM forward-propagation says about one zone (PRD §6.5,
    estimator 2). This is the *causal* estimator: it knows a surge at G3 will
    reach Z05 in four minutes because it knows the graph, the distances and
    the capacities."""

    ttc_min: Optional[float]  # minutes until predicted to cross Orange; None = not within horizon
    peak_crs: float
    peak_at_min: float
    drivers_at_crossing: dict[str, float]
    # (minutes from now, crs, pressure) at every persistence-sustained step of
    # the horizon — what the dashboard's zone drill-down overlays on the
    # actual trend as the "predicted" curve (PRD §9.1, task 4.4). Empty until
    # the persistence window fills, same as `peak_crs`/`ttc_min` — a forecast
    # this module would not itself trust is not one to draw as a line either.
    trajectory: list[tuple[float, float, float]] = field(default_factory=list)
    # Peak sustained crowd pressure over the horizon, s^-2. The quantity
    # PRD §7.2 ranks counterfactuals on ("Delta peak_pressure_reduction") —
    # tracked here rather than re-derived from `trajectory` so the two can
    # never disagree.
    peak_pressure: float = 0.0


class Forecaster(Protocol):
    def forecast(self) -> dict[str, ZoneForecast]: ...


# ---------------------------------------------------------------------------
# Per-zone hysteresis (PRD §6.6)
# ---------------------------------------------------------------------------


@dataclass
class _ZoneRisk:
    density: deque[float]
    pressure: deque[float]
    level: int = 0
    below_ticks: int = 0


class RiskEngine:
    """Turns fused kinematics into a scored, levelled, forecast ZoneState.

    One instance owns the per-zone history the estimators need; `reset()`
    drops it, which is what the simulator's seek/reset must call so a replay
    never regresses a trend across a discontinuity in time.
    """

    def __init__(self, twin: Twin, cfg: Config, forecaster: Optional[Forecaster] = None):
        self.twin = twin
        self.cfg = cfg
        self.forecaster = forecaster
        self.tick_seconds = cfg.simulation.tick_seconds
        self.tick_index = 0

        self._regression_ticks = max(3, round(cfg.risk.density_regression_seconds / self.tick_seconds))
        self._holt_ticks = max(3, round(cfg.risk.holt.window_seconds / self.tick_seconds))
        self._deescalate_ticks = max(1, round(cfg.alerting.min_deescalate_seconds / self.tick_seconds))
        self._zones: dict[str, _ZoneRisk] = {}
        self._forecast: dict[str, ZoneForecast] = {}

    def reset(self) -> None:
        self.tick_index = 0
        self._zones.clear()
        self._forecast.clear()

    def _zone(self, zone_id: str) -> _ZoneRisk:
        if zone_id not in self._zones:
            self._zones[zone_id] = _ZoneRisk(
                density=deque(maxlen=self._holt_ticks),
                pressure=deque(maxlen=self._holt_ticks),
            )
        return self._zones[zone_id]

    # -- The per-tick entry point -----------------------------------------

    def score_tick(self, states: list[ZoneState]) -> list[ZoneState]:
        """Complete each fused ZoneState in place with the derived state
        vector, its CRS and decomposition, its hysteretic level, and TTC."""
        self.tick_index += 1
        self._refresh_forecast()
        configured_kappa = self.twin.counterflow_map()

        for st in states:
            self._complete_kinematics(st, configured_kappa.get(st.zone_id, 0.0))
            zr = self._zone(st.zone_id)
            zr.density.append(st.density)
            zr.pressure.append(st.density * st.speed_var)

            st.density_roc = least_squares_slope(
                list(zr.density)[-self._regression_ticks :], self.tick_seconds / 60.0
            )
            result = score(
                Kinematics(
                    density=st.density,
                    speed_var=st.speed_var,
                    divergence=st.divergence,
                    counterflow=st.counterflow_ratio,
                    density_roc=st.density_roc,
                    jostle=st.jostle_fraction,
                ),
                self.cfg,
            )
            st.pressure = result.pressure
            st.crs = result.crs
            st.drivers = result.drivers
            st.level = self._apply_hysteresis(zr, result.crs)

            forecast = self._forecast.get(st.zone_id)
            st.crs_forecast = forecast.peak_crs if forecast else None
            st.ttc_min = self._time_to_critical(zr, st, forecast, result.crs)
        return states

    def forecast_for(self, zone_id: str) -> Optional[ZoneForecast]:
        return self._forecast.get(zone_id)

    # -- State vector completion (PRD §6.1) -------------------------------

    def _complete_kinematics(self, st: ZoneState, configured_kappa: float) -> None:
        """kappa and Q are the two state-vector entries that need more than
        this tick's observations: kappa because a passage can carry declared
        counterflow no sensor in the zone can see, and Q because it is defined
        across the zone's controlling edge, which only the twin knows."""
        st.counterflow_ratio = max(st.counterflow_ratio, configured_kappa)

        if st.throughflow == 0.0:
            # No lane reported a throughflow, so fall back on the pedestrian
            # fundamental relation q = rho * v * w across the controlling edge.
            edge = self.twin.controlling_edge(st.zone_id)
            if edge is not None:
                speed = math.hypot(*st.velocity)
                st.throughflow = st.density * speed * edge.width_m

    # -- Levels (PRD §6.4, §6.6) ------------------------------------------

    def _apply_hysteresis(self, zr: _ZoneRisk, crs: float) -> RiskLevel:
        """Escalate the moment a threshold is crossed; de-escalate only once
        the score has sat `hysteresis_drop` points below the level's entry
        threshold for a full hold period. Alerts that flap are alerts that get
        switched off, which is the failure mode this prevents."""
        target = raw_level(crs, self.cfg)
        if target > zr.level:
            zr.level = target
            zr.below_ticks = 0
        elif zr.level > 0:
            exit_threshold = self.cfg.levels.boundaries()[zr.level - 1] - self.cfg.alerting.hysteresis_drop
            if crs < exit_threshold:
                zr.below_ticks += 1
                if zr.below_ticks >= self._deescalate_ticks:
                    zr.level -= 1
                    zr.below_ticks = 0
            else:
                zr.below_ticks = 0
        return LEVEL_NAMES[zr.level]

    # -- Time-To-Critical (PRD §6.5) --------------------------------------

    def _refresh_forecast(self) -> None:
        if self.forecaster is None:
            return
        if self.tick_index == 1 or self.tick_index % self.cfg.simulation.forecast_refresh_ticks == 0:
            self._forecast = self.forecaster.forecast()

    def _time_to_critical(
        self, zr: _ZoneRisk, st: ZoneState, forecast: Optional[ZoneForecast], crs: float
    ) -> Optional[float]:
        """`TTC = min(TTC_trend, TTC_twin)` — the more pessimistic of the two
        estimators (PRD §6.5), capped at the forecast horizon because a linear
        extrapolation half an hour out is not a forecast, it is a guess.

        Both estimators answer exactly one question: how many minutes until
        this zone crosses into Orange. That has to be a single quantity, since
        it is what the alert gate tests and what an operator reads off the
        screen — an estimator that answered "time until density reaches
        4 p/m^2" instead would report zero minutes for a plaza sitting
        comfortably at 4 p/m^2 and flowing freely, which is exactly the
        false alarm this system exists not to raise.

        Zero once the zone is already there; there is no time left to give
        back.
        """
        if crs > self.cfg.levels.boundaries()[1]:
            return 0.0
        candidates: list[float] = []
        trend = self._trend_ttc(zr, st)
        if trend is not None:
            candidates.append(trend)
        if forecast is not None and forecast.ttc_min is not None:
            candidates.append(forecast.ttc_min)
        if not candidates:
            return None
        ttc = min(candidates)
        return ttc if ttc <= self.cfg.simulation.horizon_minutes else None

    def _trend_ttc(self, zr: _ZoneRisk, st: ZoneState) -> Optional[float]:
        """Estimator 1: smooth this zone's density and pressure forward, and
        find the first moment the risk model — evaluated on those projected
        values, with the zone's other factors held where they are now —
        crosses Orange. Projecting the two dominant factors through the actual
        CRS rather than against bare thresholds is what keeps this estimator
        answering the same question the twin propagation does.

        Divergence is re-derived at every projected step from continuity,
        `grad.v = -(drho/dt)/rho`, rather than frozen at today's value.
        Freezing it is what makes a naive trend estimator wildly pessimistic
        the instant a passage closes: compression is a *relative* rate, so it
        is at its most extreme when the zone is still nearly empty, and
        holding that transient across a fifteen-minute projection asserts a
        crowd compressing at its initial rate long after it has filled."""
        alpha, beta = self.cfg.risk.holt.alpha, self.cfg.risk.holt.beta
        h_rho = holt(list(zr.density), alpha, beta)
        h_p = holt(list(zr.pressure), alpha, beta)
        if h_rho is None or h_p is None:
            return None
        if h_rho.trend <= 0.0 and h_p.trend <= 0.0:
            return None  # not deteriorating; the crossing never arrives

        orange = self.cfg.levels.boundaries()[1]
        step_ticks = max(1, round(self.cfg.simulation.forecast_tick_seconds / self.tick_seconds))
        step_min = step_ticks * self.tick_seconds / 60.0
        n_steps = max(1, round(self.cfg.simulation.horizon_minutes / step_min))
        roc_per_min = h_rho.trend * 60.0 / self.tick_seconds

        # Cheap exact bound before the walk. Both projections are linear in
        # the step index, so each factor is extremal at one end or the other
        # of the window: density and pressure at whichever end their trend
        # points to, compression at the smaller density. Scoring that
        # combination bounds the whole window from above, and if the bound
        # does not reach Orange no step inside it can — which is the case for
        # almost every zone on almost every tick.
        ends = (step_ticks, n_steps * step_ticks)
        rho_lo, rho_hi = sorted(max(1e-6, h_rho.level + h_rho.trend * h) for h in ends)
        p_hi = max(h_p.level + h_p.trend * h for h in ends)
        bound = score(
            Kinematics(
                density=rho_hi,
                speed_var=max(0.0, p_hi) / rho_hi,
                divergence=-(roc_per_min / 60.0) / rho_lo,
                counterflow=st.counterflow_ratio,
                density_roc=roc_per_min,
                jostle=st.jostle_fraction,
            ),
            self.cfg,
        )
        if bound.crs <= orange:
            return None

        for k in range(1, n_steps + 1):
            ahead = k * step_ticks
            rho = h_rho.level + h_rho.trend * ahead
            pressure = h_p.level + h_p.trend * ahead
            if rho <= 1e-6:
                continue
            projected = score(
                Kinematics(
                    density=rho,
                    speed_var=max(0.0, pressure) / rho,
                    divergence=-(roc_per_min / 60.0) / rho,
                    counterflow=st.counterflow_ratio,
                    density_roc=roc_per_min,
                    jostle=st.jostle_fraction,
                ),
                self.cfg,
            )
            if projected.crs > orange:
                return k * step_min
        return None
