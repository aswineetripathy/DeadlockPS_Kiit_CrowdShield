"""`TwinPropagator` — the causal TTC estimator (PRD §6.5 estimator 2) and,
as of Phase 4, the source of the zone drill-down's forecast trajectory
(PRD §9.1 task 4.4)."""

from __future__ import annotations

from tests.conftest import SCENARIO_PATH, build_pipeline


def test_forecast_is_available_after_the_first_tick():
    """`_refresh_forecast` runs on tick_index == 1 — a drill-down opened
    moments after the sim starts should not see an empty forecast."""
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    pipeline.process(engine.to_observations(engine.step()))
    forecast = pipeline.risk.forecast_for("Z05")
    assert forecast is not None


def test_trajectory_only_starts_once_the_persistence_window_has_filled():
    """§6.5/§6.6: a projected score is only believed once it has held for
    `persistence_ticks` consecutive forecast steps — the trajectory must not
    include the unfiltered transient at the head of the projection."""
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    pipeline.process(engine.to_observations(engine.step()))
    forecast = pipeline.risk.forecast_for("Z05")
    persistence = pipeline.cfg.alerting.persistence_ticks
    dt = pipeline.cfg.simulation.forecast_tick_seconds
    first_t_min = forecast.trajectory[0][0]
    assert first_t_min == persistence * dt / 60.0


def test_trajectory_is_ordered_and_bounded_by_the_horizon():
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    pipeline.process(engine.to_observations(engine.step()))
    forecast = pipeline.risk.forecast_for("Z05")
    t_values = [t for t, _, _ in forecast.trajectory]
    assert t_values == sorted(t_values)
    assert t_values[-1] <= pipeline.cfg.simulation.horizon_minutes


def test_peak_crs_is_the_max_of_the_trajectory():
    """Consistency: `peak_crs` is derived from exactly the same sustained
    scores the trajectory records, so it must never exceed the trajectory's
    own maximum."""
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    for _ in range(300):  # into the surge, where Z05's forecast is not flat
        pipeline.process(engine.to_observations(engine.step()))
    forecast = pipeline.risk.forecast_for("Z05")
    assert forecast.trajectory, "Z05 should have a non-trivial forecast this deep into the surge"
    assert forecast.peak_crs == max(crs for _, crs, _ in forecast.trajectory)


def test_trajectory_pressure_is_never_negative():
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    for _ in range(300):
        pipeline.process(engine.to_observations(engine.step()))
    forecast = pipeline.risk.forecast_for("Z05")
    assert all(pressure >= 0.0 for _, _, pressure in forecast.trajectory)
