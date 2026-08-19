"""Risk engine: the CRS, its decomposition, level hysteresis, and TTC."""

import pytest

from app.config import Config
from app.risk import (
    FACTORS,
    Kinematics,
    RiskEngine,
    holt,
    least_squares_slope,
    norm,
    raw_level,
    score,
)
from app.schemas import ZoneState

FREE_FLOW_VARIANCE = (0.06 * 1.34) ** 2  # coherent gait dispersion at full walking speed


def kin(**overrides) -> Kinematics:
    base = dict(density=0.0, speed_var=0.0, divergence=0.0, counterflow=0.0, density_roc=0.0, jostle=0.0)
    return Kinematics(**{**base, **overrides})


# -- The score ------------------------------------------------------------


def test_norm_clamps_both_ends():
    assert norm(-3.0) == 0.0
    assert norm(0.4) == 0.4
    assert norm(9.0) == 1.0


def test_empty_zone_scores_near_zero_and_attributes_nothing(cfg):
    result = score(kin(), cfg)
    assert result.crs < 2.0
    assert result.drivers == {}  # nothing contributed, so there is nothing to attribute


def test_drivers_cover_every_factor_and_sum_to_one(cfg):
    result = score(kin(density=3.2, speed_var=0.0054, divergence=-0.002, counterflow=0.35, density_roc=0.42, jostle=0.27), cfg)
    assert set(result.drivers) == set(FACTORS)
    assert sum(result.drivers.values()) == pytest.approx(1.0)


def test_crs_is_bounded_by_the_logistic(cfg):
    """No input combination can leave 0-100, which is what lets the level
    table and every downstream threshold be stated as plain numbers."""
    extreme = kin(density=99.0, speed_var=99.0, divergence=-99.0, counterflow=1.0, density_roc=99.0, jostle=1.0)
    assert 0.0 < score(kin(), cfg).crs < score(extreme, cfg).crs < 100.0


def test_pressure_is_density_times_velocity_variance(cfg):
    """P = rho * sigma^2_v — Helbing, Johansson & Al-Abideen (2007), PRD §6.2."""
    assert score(kin(density=4.0, speed_var=0.0075), cfg).pressure == pytest.approx(0.03)


def test_flowing_and_blocked_crowds_at_identical_density_score_differently(cfg):
    """The central claim of PRD §6.2 stated as a test: density alone cannot
    tell a safe crowd from a lethal one, and this model does not try to."""
    density = 4.0
    flowing = score(kin(density=density, speed_var=FREE_FLOW_VARIANCE * 0.25), cfg)
    blocked = score(
        kin(density=density, speed_var=0.0055, divergence=-0.004, density_roc=0.42, jostle=0.34), cfg
    )
    assert flowing.crs < 30.0  # green: dense but moving
    assert blocked.crs > 60.0  # orange or worse: same density, being crushed
    # And the explanation points at the mechanism, not at the headcount.
    assert blocked.drivers["pressure"] > blocked.drivers["density"]


def test_a_smoothly_flowing_crowd_never_reaches_turbulence_onset(cfg):
    """The gait-dispersion constant is calibrated so coherent flow stays well
    under Helbing's P_crit at *every* density — otherwise the pressure term
    would saturate on a busy-but-safe venue and the whole model would be a
    density threshold wearing a hat."""
    walking_speed = cfg.twin.walking_speed
    worst = 0.0
    for i in range(1, 81):
        density = i * 0.1
        speed = walking_speed * max(0.0, 1.0 - density / 8.0)
        worst = max(worst, score(kin(density=density, speed_var=(0.06 * speed) ** 2), cfg).pressure)
    assert worst < 0.5 * cfg.risk.p_crit


def test_score_rises_monotonically_with_each_factor(cfg):
    base = kin(density=2.0, speed_var=0.004, divergence=-0.001, counterflow=0.2, density_roc=0.3, jostle=0.2)
    worse = {
        "density": kin(density=4.0, speed_var=0.004, divergence=-0.001, counterflow=0.2, density_roc=0.3, jostle=0.2),
        "speed_var": kin(density=2.0, speed_var=0.008, divergence=-0.001, counterflow=0.2, density_roc=0.3, jostle=0.2),
        "divergence": kin(density=2.0, speed_var=0.004, divergence=-0.006, counterflow=0.2, density_roc=0.3, jostle=0.2),
        "counterflow": kin(density=2.0, speed_var=0.004, divergence=-0.001, counterflow=0.9, density_roc=0.3, jostle=0.2),
        "density_roc": kin(density=2.0, speed_var=0.004, divergence=-0.001, counterflow=0.2, density_roc=0.9, jostle=0.2),
        "jostle": kin(density=2.0, speed_var=0.004, divergence=-0.001, counterflow=0.2, density_roc=0.3, jostle=0.9),
    }
    for factor, worse_kin in worse.items():
        assert score(worse_kin, cfg).crs > score(base, cfg).crs, factor


def test_positive_divergence_is_not_risk(cfg):
    """Only compression counts. A zone whose flow field is *diverging* is
    emptying, which is the opposite of dangerous."""
    expanding = score(kin(density=3.0, speed_var=0.004, divergence=0.05), cfg)
    still = score(kin(density=3.0, speed_var=0.004, divergence=0.0), cfg)
    assert expanding.crs == pytest.approx(still.crs)


# -- Levels ----------------------------------------------------------------


def test_level_boundaries_match_the_calibration_table(cfg):
    green, amber, orange, red = cfg.levels.boundaries()
    assert raw_level(green, cfg) == 0
    assert raw_level(green + 0.1, cfg) == 1
    assert raw_level(amber + 0.1, cfg) == 2
    assert raw_level(orange + 0.1, cfg) == 3
    assert raw_level(red + 0.1, cfg) == 4


def _engine(twin, cfg) -> RiskEngine:
    return RiskEngine(twin, cfg, forecaster=None)


def _drive(engine: RiskEngine, zone_id: str, crs_series, twin) -> list[str]:
    """Feed a synthetic CRS trajectory through the hysteresis tracker."""
    zr = engine._zone(zone_id)
    return [engine._apply_hysteresis(zr, crs) for crs in crs_series]


def test_escalation_is_immediate(twin, cfg):
    engine = _engine(twin, cfg)
    levels = _drive(engine, "Z05", [10.0, 80.0], twin)
    assert levels == ["green", "red"]


def test_de_escalation_needs_both_a_margin_and_a_hold(twin, cfg):
    """Escalate at T, drop only below T-8 and only after the hold period —
    the flapping that makes operators switch alerting off (PRD §6.6)."""
    engine = _engine(twin, cfg)
    hold_ticks = round(cfg.alerting.min_deescalate_seconds / cfg.simulation.tick_seconds)
    orange_entry = cfg.levels.boundaries()[1]  # 54: above it is Orange

    _drive(engine, "Z05", [60.0], twin)
    assert engine._zones["Z05"].level == 2

    # Just inside the hysteresis band: no de-escalation however long it holds.
    assert set(_drive(engine, "Z05", [orange_entry - 1.0] * (hold_ticks * 2), twin)) == {"orange"}

    # Below the band, but not yet for long enough.
    below = orange_entry - cfg.alerting.hysteresis_drop - 1.0
    assert _drive(engine, "Z05", [below] * (hold_ticks - 1), twin)[-1] == "orange"
    assert _drive(engine, "Z05", [below], twin)[-1] == "amber"


def test_a_brief_dip_does_not_reset_the_hold(twin, cfg):
    engine = _engine(twin, cfg)
    hold_ticks = round(cfg.alerting.min_deescalate_seconds / cfg.simulation.tick_seconds)
    _drive(engine, "Z05", [60.0], twin)
    below = cfg.levels.boundaries()[1] - cfg.alerting.hysteresis_drop - 1.0
    _drive(engine, "Z05", [below] * (hold_ticks - 2), twin)
    _drive(engine, "Z05", [60.0], twin)  # back up: the clock restarts
    assert _drive(engine, "Z05", [below] * (hold_ticks - 1), twin)[-1] == "orange"


# -- Trend estimators ------------------------------------------------------


def test_slope_recovers_a_known_rate():
    """0.02 p/m^2 per 2 s tick is 0.6 p/m^2/min."""
    series = [0.02 * i for i in range(30)]
    assert least_squares_slope(series, 2.0 / 60.0) == pytest.approx(0.6)


def test_slope_of_a_flat_series_is_zero():
    assert least_squares_slope([3.0] * 30, 2.0 / 60.0) == pytest.approx(0.0)


def test_slope_needs_a_few_samples():
    assert least_squares_slope([1.0, 2.0], 2.0 / 60.0) == 0.0


def test_holt_tracks_a_linear_ramp():
    state = holt([0.1 * i for i in range(150)], 0.3, 0.1)
    assert state is not None
    assert state.trend == pytest.approx(0.1, rel=0.05)
    assert state.level == pytest.approx(14.9, rel=0.05)


def test_holt_reports_a_falling_trend_as_negative():
    state = holt([10.0 - 0.05 * i for i in range(150)], 0.3, 0.1)
    assert state is not None and state.trend < 0


def test_ttc_is_zero_once_the_zone_is_already_orange(twin, cfg):
    engine = _engine(twin, cfg)
    zr = engine._zone("Z05")
    st = ZoneState(zone_id="Z05")
    assert engine._time_to_critical(zr, st, None, crs=70.0) == 0.0


def test_a_dense_but_steady_zone_reports_no_time_to_critical(twin, cfg):
    """The regression this protects against: an estimator that projected
    density to a bare 4 p/m^2 threshold reported "0 minutes" for the plaza in
    `busy-but-safe`, which sits at 4 p/m^2 and flows freely for two hours."""
    engine = _engine(twin, cfg)
    zr = engine._zone("Z04")
    speed_var = (0.06 * cfg.twin.walking_speed * 0.5) ** 2
    for _ in range(engine._holt_ticks):
        zr.density.append(4.0)
        zr.pressure.append(4.0 * speed_var)
    st = ZoneState(zone_id="Z04", density=4.0, speed_var=speed_var)
    assert engine._time_to_critical(zr, st, None, crs=12.0) is None


def test_a_deteriorating_zone_reports_a_finite_time_to_critical(twin, cfg):
    engine = _engine(twin, cfg)
    zr = engine._zone("Z05")
    for i in range(engine._holt_ticks):
        density = 0.5 + 0.014 * i
        zr.density.append(density)
        zr.pressure.append(density * 0.006)
    st = ZoneState(zone_id="Z05", density=zr.density[-1], speed_var=0.006, divergence=-0.004)
    ttc = engine._time_to_critical(zr, st, None, crs=40.0)
    assert ttc is not None and 0.0 < ttc <= cfg.simulation.horizon_minutes


def test_ttc_takes_the_pessimistic_estimator(twin, cfg):
    """PRD §6.5: TTC = min(TTC_trend, TTC_twin)."""
    from app.risk import ZoneForecast

    engine = _engine(twin, cfg)
    zr = engine._zone("Z05")
    st = ZoneState(zone_id="Z05")
    forecast = ZoneForecast(ttc_min=3.0, peak_crs=80.0, peak_at_min=9.0, drivers_at_crossing={})
    assert engine._time_to_critical(zr, st, forecast, crs=20.0) == 3.0


def test_ttc_beyond_the_horizon_is_reported_as_unknown(twin, cfg):
    from app.risk import ZoneForecast

    engine = _engine(twin, cfg)
    beyond = cfg.simulation.horizon_minutes + 5.0
    forecast = ZoneForecast(ttc_min=beyond, peak_crs=60.0, peak_at_min=beyond, drivers_at_crossing={})
    assert engine._time_to_critical(engine._zone("Z05"), ZoneState(zone_id="Z05"), forecast, crs=20.0) is None


# -- State-vector completion ----------------------------------------------


def test_configured_kappa_is_capacity_weighted_over_open_passages(twin):
    """Declared counterflow on one passage is diluted by the zone's other
    open passages, because kappa is a zone-level quantity: with the corridor's
    onward exit still open, only the approach carries the conflict."""
    twin.edges["Z04->Z05"].counterflow_ratio = 0.35
    approach = twin.edge_capacity_pps(twin.edges["Z04->Z05"])
    onward = twin.edge_capacity_pps(twin.edges["Z05->Z06"])
    assert twin.configured_counterflow("Z05") == pytest.approx(0.35 * approach / (approach + onward))

    # Close the onward passage and every remaining route in or out of the
    # corridor is the counterflowing one — which is exactly the crush case.
    twin.edges["Z05->Z06"].state = "closed"
    assert twin.configured_counterflow("Z05") == pytest.approx(0.35)


def test_kappa_takes_the_worse_of_measured_and_configured(twin, cfg):
    engine = _engine(twin, cfg)

    measured_lower = ZoneState(zone_id="Z05", counterflow_ratio=0.1)
    engine._complete_kinematics(measured_lower, 0.35)
    assert measured_lower.counterflow_ratio == pytest.approx(0.35)

    measured_higher = ZoneState(zone_id="Z05", counterflow_ratio=0.8)
    engine._complete_kinematics(measured_higher, 0.35)
    assert measured_higher.counterflow_ratio == pytest.approx(0.8)


def test_throughflow_falls_back_to_the_fundamental_relation(twin, cfg):
    """A lane that reports no Q still gets one, from q = rho * v * w across
    the zone's controlling edge."""
    engine = _engine(twin, cfg)
    st = ZoneState(zone_id="Z05", density=2.0, velocity=(0.6, 0.0), throughflow=0.0)
    engine._complete_kinematics(st, 0.0)
    width = twin.controlling_edge("Z05").width_m
    assert st.throughflow == pytest.approx(2.0 * 0.6 * width)


def test_a_reported_throughflow_is_not_overwritten(twin, cfg):
    engine = _engine(twin, cfg)
    st = ZoneState(zone_id="Z05", density=2.0, velocity=(0.6, 0.0), throughflow=7.2)
    engine._complete_kinematics(st, 0.0)
    assert st.throughflow == pytest.approx(7.2)


def test_reset_clears_all_trend_state(twin, cfg):
    engine = _engine(twin, cfg)
    engine.score_tick([ZoneState(zone_id="Z05", density=1.0)])
    assert engine._zones and engine.tick_index == 1
    engine.reset()
    assert not engine._zones and engine.tick_index == 0


def test_windows_are_measured_in_ticks_not_wall_clock(twin, cfg):
    """Every window is a tick count, so replaying at 8x does not make a
    rate-of-change read eight times too fast."""
    engine = _engine(twin, cfg)
    assert engine._regression_ticks == round(cfg.risk.density_regression_seconds / cfg.simulation.tick_seconds)
    assert engine._holt_ticks == round(cfg.risk.holt.window_seconds / cfg.simulation.tick_seconds)
    assert engine._deescalate_ticks == round(cfg.alerting.min_deescalate_seconds / cfg.simulation.tick_seconds)
