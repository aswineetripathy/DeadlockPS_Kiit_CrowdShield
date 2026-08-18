import pytest

from app.sim.engine import CTMEngine, TICK_SECONDS
from app.sim.loader import load_scenario
from app.twin import Twin
from tests.conftest import SCENARIO_PATH, TWIN_PATH


def _run(minutes: float | None = None):
    t = Twin.load(TWIN_PATH)
    scenario = load_scenario(SCENARIO_PATH, t)
    engine = CTMEngine(t, scenario)
    duration = minutes if minutes is not None else scenario.duration_min
    n_steps = int(duration * 60 / TICK_SECONDS)
    history = []
    for _ in range(n_steps):
        ticks = engine.step()
        history.append((engine.state.t_min, ticks))
    return engine, history


def test_scenario_loads_and_validates_against_twin():
    t = Twin.load(TWIN_PATH)
    scenario = load_scenario(SCENARIO_PATH, t)
    assert scenario.name.startswith("Evening darshan surge")
    assert len(scenario.arrival_profile) == 3
    assert len(scenario.events) == 2


def test_z05_stays_near_empty_before_barricade_closes():
    engine, history = _run(minutes=20)
    _, ticks = history[-1]
    # Before t=21min the only route out of Z05 is open, so it should not
    # meaningfully accumulate — a handful of people mid-transit, not a crowd.
    assert ticks["Z05"].density < 0.5


def test_z05_congests_after_barricade_closes_at_t21():
    engine, history = _run(minutes=32)
    density_at = {round(t): ticks["Z05"].density for t, ticks in history}
    assert density_at[21] < 1.0  # right at closure, backup has barely started
    assert density_at[30] > 4.0  # past Orange onset (rho_crit=4) within ~9 min
    # exit gate: "visibly congests around t~21min" — monotonically rising
    # density through the compression phase, not a fluke single-tick spike.
    samples = [d for t, d in sorted(density_at.items()) if 21 <= t <= 30]
    assert all(b >= a - 1e-6 for a, b in zip(samples, samples[1:]))


def test_z05_reaches_jam_capacity_if_never_relieved():
    engine, history = _run(minutes=45)
    _, ticks = history[-1]
    z05 = ticks["Z05"]
    assert z05.density == pytest.approx(8.0, abs=0.05)
    assert z05.velocity == pytest.approx((0.0, 0.0), abs=0.01)


def test_upstream_zone_backs_up_once_corridor_saturates():
    """The bottleneck being *at* Z05 rather than the gate is what makes this
    a corridor-crush story rather than a simple queueing story: Z04 should
    still be building up heavily by the end, not draining."""
    engine, history = _run(minutes=45)
    _, ticks = history[-1]
    assert ticks["Z04"].count > 30_000


def test_events_applied_exactly_once():
    engine, history = _run(minutes=45)
    assert engine.twin.edges["Z05->Z06"].state == "closed"
    assert engine.twin.edges["Z04->Z05"].counterflow_ratio == 0.35
    assert len(engine.state.applied_events) == 2


def test_population_is_conserved():
    """Every person is either still on-site or has departed via a gate —
    nobody is created or silently destroyed by the flow/rationing math."""
    engine, history = _run(minutes=45)
    total_occupied = sum(o["inbound"] + o["outbound"] for o in engine.state.occupancy.values())
    assert total_occupied + engine.state.cumulative_departures == pytest.approx(
        engine.state.cumulative_arrivals, rel=1e-6
    )


def test_darshan_visitors_reach_the_prasad_counter_and_can_exit():
    """Regression for a real bug: OUTBOUND_NEXT initially had no entry for
    Z08, so the darshan dwell converted inbound->outbound at the sanctum but
    nothing routed that outbound population onward — it piled up at Z08
    forever instead of continuing to Z09 and eventually exiting via G4."""
    engine, history = _run(minutes=20)  # before the barricade closes the return path
    occ = engine.state.occupancy
    assert occ["Z09"]["outbound"] > 0 or occ["Z06"]["outbound"] > 0
    assert engine.state.cumulative_departures > 0


def test_observations_are_well_formed():
    engine, history = _run(minutes=25)
    _, ticks = history[-1]
    obs = engine.to_observations(ticks)
    assert len(obs) == 14
    z05_obs = next(o for o in obs if o.zone_id == "Z05")
    assert z05_obs.modality == "sim"
    assert z05_obs.source_id == "sim"
    assert z05_obs.count is not None and z05_obs.count >= 0
    assert z05_obs.density is not None and z05_obs.density >= 0


def test_reset_returns_to_empty_venue():
    engine, _ = _run(minutes=10)
    engine.reset()
    assert all(o["inbound"] == 0 and o["outbound"] == 0 for o in engine.state.occupancy.values())
    assert engine.state.t_min == 0


def test_reset_after_barricade_event_reopens_the_edge():
    """Regression: reset() must undo the twin mutations scenario events made
    (edge/gate state, counterflow_ratio), not just clear occupancy — otherwise
    a seek-to-start-and-replay leaves Z05->Z06 permanently closed."""
    engine, _ = _run(minutes=25)  # past t=21 and t=24, both events fired
    assert engine.twin.edges["Z05->Z06"].state == "closed"
    assert engine.twin.edges["Z04->Z05"].counterflow_ratio == 0.35

    engine.reset()

    assert engine.twin.edges["Z05->Z06"].state == "open"
    assert engine.twin.edges["Z04->Z05"].counterflow_ratio == 0.0
    assert engine.state.applied_events == set()
