"""
End-to-end scenario measurements — the two numbers Phase 2 is judged on.

These run the full 45-minute surge and the full 2-hour benign replay through
the same pipeline the server runs, which is slower than a unit test and is
the point: an alert lead time or a false-positive count measured on anything
other than the real code path is not a measurement.
"""

import pytest

from app.risk import LEVEL_NAMES
from tests.conftest import BENIGN_SCENARIO_PATH, SCENARIO_PATH, build_pipeline


def _run(scenario_path):
    """Replay a scenario, returning the alerts that opened (snapshotted at the
    moment they fired) and each zone's first crossing into each level."""
    engine, pipeline = build_pipeline(scenario_path)
    n_ticks = int(engine.scenario.duration_min * 60 / engine.tick_seconds)

    opened, first_crossing, latencies = [], {}, []
    peak = {}
    for _ in range(n_ticks):
        result = pipeline.process(engine.to_observations(engine.step()))
        latencies.append(result.duration_ms)
        t_min = engine.state.t_min
        for z in result.zones:
            peak[z.zone_id] = max(peak.get(z.zone_id, 0.0), z.crs)
            reached = LEVEL_NAMES.index(z.level)
            for level in ("orange", "red", "critical"):
                key = (z.zone_id, level)
                if key not in first_crossing and reached >= LEVEL_NAMES.index(level):
                    first_crossing[key] = t_min
        for ev in result.alert_events:
            if ev.kind == "opened":
                opened.append((t_min, ev.alert.model_copy(deep=True)))
    return opened, first_crossing, latencies, peak


@pytest.fixture(scope="module")
def surge():
    return _run(SCENARIO_PATH)


@pytest.fixture(scope="module")
def benign():
    return _run(BENIGN_SCENARIO_PATH)


# -- darshan-surge: the exit gate ------------------------------------------


def test_the_corridor_is_the_only_zone_that_alerts(surge):
    opened, _, _, _ = surge
    assert [a.zone_id for _, a in opened] == ["Z05"]


def test_the_alert_fires_within_a_minute_of_the_barricade_collapsing(surge):
    """The scenario closes Z05->Z06 at t=21. Nothing about the corridor is
    dangerous yet at that point — it holds 28 people — so this is the twin
    propagation reacting to the venue's configuration, not the risk engine
    reacting to a crowd."""
    opened, _, _, _ = surge
    t_min, alert = opened[0]
    assert 21.0 <= t_min <= 22.0
    assert alert.basis == "forecast"
    assert alert.crs_observed < 30.0  # still green on the map when it fires


def test_the_alert_gives_at_least_five_minutes_over_risk_onset(surge):
    """PRD §16: lead time >= 5 min, target 8-10."""
    opened, first_crossing, _, _ = surge
    t_min, _ = opened[0]
    assert first_crossing[("Z05", "orange")] - t_min >= 5.0


def test_the_alert_gives_eight_to_ten_minutes_over_crush_conditions(surge):
    """Red is where PRD §6.4 puts crush conditions and the emergency protocol.
    That is the number the product promise is really about."""
    opened, first_crossing, _, _ = surge
    t_min, _ = opened[0]
    assert 8.0 <= first_crossing[("Z05", "red")] - t_min <= 10.0


def test_the_alert_carries_a_complete_explanation(surge):
    opened, _, _, _ = surge
    _, alert = opened[0]
    assert sum(alert.drivers.values()) == pytest.approx(1.0, abs=1e-3)
    assert alert.ttc_min is not None and alert.ttc_min <= 10.0
    assert alert.corroborated_by == ["sim"]


def test_the_explanation_is_dominated_by_mechanism_not_headcount(surge):
    """The exit gate for this phase: the decomposition has to be led by
    turbulence and compression, not by raw density. A system whose answer is
    "there are a lot of people here" has not said anything a camera wall
    could not."""
    opened, _, _, _ = surge
    _, alert = opened[0]
    mechanism = alert.drivers["pressure"] + alert.drivers["compression"]
    assert alert.drivers["pressure"] == max(alert.drivers.values())
    assert mechanism > alert.drivers["density"]


def test_the_corridor_reaches_crush_conditions_and_stays_there(surge):
    """Once jammed solid the crowd stops moving, so rho-dot and divergence
    fall to zero and the raw score dips. Hysteresis is what keeps the board
    red — a corridor at 8 p/m^2 must not quietly downgrade itself because it
    has run out of room to get worse."""
    _, first_crossing, _, peak = surge
    assert peak["Z05"] > 80.0
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    for _ in range(int(45 * 60 / engine.tick_seconds)):
        pipeline.process(engine.to_observations(engine.step()))
    final = pipeline.store.latest["Z05"]
    assert final.density == pytest.approx(8.0, abs=0.05)
    assert final.crs < 80.0  # the raw score has dipped
    assert final.level == "red"  # ...and the level has not


# -- busy-but-safe: the false-positive measurement -------------------------


def test_two_hours_of_benign_peak_flow_raises_no_alerts(benign):
    """PRD §6.6: the number that has to be zero. The Inner Approach holds
    ~4 p/m^2 for ninety minutes — Fruin's Orange band, and exactly where a
    threshold-on-density system alarms."""
    opened, _, _, _ = benign
    assert opened == []


def test_the_benign_run_really_is_busy(benign):
    """Guards the measurement above from becoming vacuous: if the control run
    stopped being dense, "zero false alarms" would stop meaning anything."""
    engine, pipeline = build_pipeline(BENIGN_SCENARIO_PATH)
    for _ in range(int(engine.scenario.duration_min * 60 / engine.tick_seconds)):
        pipeline.process(engine.to_observations(engine.step()))
    assert pipeline.store.latest["Z04"].density > 3.5


def test_no_zone_leaves_green_on_the_benign_run(benign):
    _, _, _, peak = benign
    assert max(peak.values()) < 30.0


# -- Budget ----------------------------------------------------------------


def test_tick_latency_is_far_inside_budget(surge):
    """PRD §16: fuse + risk + broadcast for 14 zones under 500 ms."""
    _, _, latencies, _ = surge
    latencies.sort()
    assert latencies[int(len(latencies) * 0.95)] < 100.0
    assert max(latencies) < 500.0
