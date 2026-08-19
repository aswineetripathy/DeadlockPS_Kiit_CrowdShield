"""
`Pipeline.process_tick`'s simulated-time `ts` (see pipeline.py's module
docstring, "`ts` is derived from simulated time, not wall-clock time").

Regression coverage for a real bug this pipeline had: `process_tick`'s
default `ts` used to be `datetime.now()`, so a caller that advances many
ticks with no sleep between them — `scripts/replay.py`, `SimController.seek`,
and this test file itself — produced consecutive `ts` values only
microseconds apart instead of `tick_seconds` apart. Two Phase 3 lanes reason
about elapsed *simulated* seconds and silently broke:

  - `VisionWorker` divides a frame-to-frame pixel displacement by `dt`, so a
    near-zero `dt` inflated velocity, speed_var and pressure by orders of
    magnitude — measured on `darshan-surge`, a corridor at ~0.03 p/m^2 (28
    people in a 720 m^2 corridor) scored P/P_crit up to 25x and fired a red
    alert at t=3 min, sixteen minutes before the scenario's barricade
    collapse and with *negative* lead time over the zone's own observed
    Orange/Red crossings.
  - `MeshSwarm`'s report/rotation cadence (see that module's docstring) never
    advanced, so a phone's `next_report_at` was reached only once per fast
    run rather than every `report_interval_seconds` of simulated time.

These tests run `process_tick` back-to-back with no sleep, exactly the
failure's precondition, against real calibration and the real Z05 camera.
"""

from __future__ import annotations

from tests.conftest import SCENARIO_PATH, build_pipeline


def _run_ticks(n: int):
    engine, pipeline = build_pipeline(SCENARIO_PATH, multimodal=True)
    results = []
    for _ in range(n):
        results.append(pipeline.process_tick(engine.step()))
    return engine, pipeline, results


def test_consecutive_ticks_advance_simulated_time_not_wall_clock():
    """Two `process_tick` calls issued back-to-back (no sleep) must still be
    `tick_seconds` apart in the `ts` fusion actually sees — the whole point
    of deriving `ts` from `engine.state.t_min` rather than `datetime.now()`."""
    engine, pipeline, _ = _run_ticks(2)
    history = pipeline.store.history_window(pipeline.store.zone_ids[0], n=2)
    assert len(history) == 2
    delta = (history[1].ts - history[0].ts).total_seconds()
    assert delta == engine.tick_seconds


def test_a_calm_early_corridor_does_not_alert_when_replayed_with_no_sleep():
    """darshan-surge's East Corridor (Z05) is nearly empty and the venue is
    calm for its first several minutes — the barricade collapse that
    actually threatens it doesn't happen until t=21. Replaying those early,
    genuinely uneventful ticks back-to-back must not raise an alert; it did,
    before this fix, from the very first tick — a red alert at t=3 min,
    purely because of how fast the replay loop executed. Three sim-minutes
    is enough to exercise the failure without paying for the vision lane's
    real per-frame cost all the way to t=21."""
    n_ticks = int(3 * 60 / 2.0)
    _, _, results = _run_ticks(n_ticks)
    opened = [ev for r in results for ev in r.alert_events if ev.kind == "opened"]
    assert opened == []


def test_vision_derived_pressure_stays_in_a_sane_range_on_a_calm_corridor():
    """The direct symptom: a near-empty corridor's vision-fused pressure must
    stay far below the turbulence-onset threshold, not spike to 100x it from
    a near-zero optical-flow `dt`."""
    engine, pipeline, results = _run_ticks(int(3 * 60 / 2.0))
    z05_states = [z for r in results for z in r.zones if z.zone_id == "Z05"]
    assert z05_states, "Z05 should report every tick once occupied"
    p_crit = pipeline.risk.cfg.risk.p_crit
    assert max(z.pressure for z in z05_states) < 2.0 * p_crit
