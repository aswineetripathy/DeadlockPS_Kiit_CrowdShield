"""Synthetic phone swarm: Lane A driven by CTM ground truth (PRD Phase-3 cut-line rung 3)."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.config import get_config
from app.sim.engine import ZoneTick
from app.sim.mesh_swarm import MeshSwarm, _nearest_speed_bucket, _split_evenly

CFG = get_config().mesh
NOW = datetime(2026, 8, 19, 12, 0, 0, tzinfo=timezone.utc)
TICK = timedelta(seconds=2)  # matches config.yaml's simulation.tick_seconds


def zone_tick(
    zone_id="Z05",
    n_in=0.0,
    n_out=0.0,
    velocity=(0.0, 0.0),
    motion_mix=None,
) -> ZoneTick:
    total = n_in + n_out
    return ZoneTick(
        zone_id=zone_id,
        occupancy_inbound=n_in,
        occupancy_outbound=n_out,
        count=round(total),
        density=total / 100.0,
        velocity=velocity,
        speed_var=0.0,
        divergence=0.0,
        counterflow=0.0,
        throughflow=0.0,
        motion_mix=motion_mix or {"walking": 1.0, "jostling": 0.0, "still": 0.0},
        frustration=0.0,
        flow_in=0.0,
        flow_out=0.0,
    )


# -- Population sampling ------------------------------------------------


def test_an_empty_zone_generates_no_phones():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    reports = swarm.generate({"Z05": zone_tick(n_in=0, n_out=0)}, NOW)
    assert reports == []


def test_phone_count_matches_penetration_of_true_occupancy():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    reports = swarm.generate({"Z05": zone_tick(n_in=1000, n_out=0)}, NOW)
    assert len(reports) == round(1000 * CFG.penetration)


def test_every_phone_gets_a_distinct_ephemeral_id():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    reports = swarm.generate({"Z05": zone_tick(n_in=2000, n_out=0)}, NOW)
    assert len({r.ephemeral_id for r in reports}) == len(reports)


def test_multiple_zones_each_get_their_own_sample():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    ticks = {"Z04": zone_tick(zone_id="Z04", n_in=500), "Z05": zone_tick(zone_id="Z05", n_in=200)}
    reports = swarm.generate(ticks, NOW)
    assert {r.zone_id for r in reports} == {"Z04", "Z05"}
    assert sum(1 for r in reports if r.zone_id == "Z04") == round(500 * CFG.penetration)
    assert sum(1 for r in reports if r.zone_id == "Z05") == round(200 * CFG.penetration)


# -- Motion-mix -> report distribution -----------------------------------


def test_reports_split_across_motion_states_matches_the_ctm_mixture():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    mix = {"walking": 0.5, "jostling": 0.3, "still": 0.2}
    reports = swarm.generate({"Z05": zone_tick(n_in=1000, motion_mix=mix)}, NOW)
    n = len(reports)
    by_state = {s: sum(1 for r in reports if r.motion_state == s) for s in mix}
    for state, fraction in mix.items():
        assert by_state[state] == pytest.approx(fraction * n, abs=2)  # largest-remainder rounding


def test_a_fully_jostling_zone_produces_only_jostling_reports():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    reports = swarm.generate(
        {"Z05": zone_tick(n_in=500, motion_mix={"walking": 0.0, "jostling": 1.0, "still": 0.0})}, NOW
    )
    assert all(r.motion_state == "jostling" for r in reports)


# -- Speed bucket assignment ----------------------------------------------


def test_still_and_jostling_phones_report_stationary_speed():
    """PRD §5.2: jostling is high-energy movement *without progress* -- the
    GPS-derived displacement speed a jostling phone reports is near zero even
    though its accelerometer is what makes it jostling in the first place."""
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    reports = swarm.generate(
        {"Z05": zone_tick(n_in=500, velocity=(2.0, 0.0), motion_mix={"walking": 0.0, "jostling": 0.5, "still": 0.5})},
        NOW,
    )
    assert all(r.speed_bucket == "stationary" for r in reports)


def test_walking_phones_report_the_bucket_nearest_the_zones_actual_speed():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    fast_zone = swarm.generate(
        {"Z05": zone_tick(n_in=500, velocity=(1.9, 0.0), motion_mix={"walking": 1.0, "jostling": 0.0, "still": 0.0})},
        NOW,
    )
    slow_zone = swarm.generate(
        {"Z05": zone_tick(n_in=500, velocity=(0.4, 0.0), motion_mix={"walking": 1.0, "jostling": 0.0, "still": 0.0})},
        NOW,
    )
    assert all(r.speed_bucket == "fast" for r in fast_zone)
    assert all(r.speed_bucket == "slow" for r in slow_zone)


def test_nearest_speed_bucket_picks_the_closest_representative_speed():
    assert _nearest_speed_bucket(0.0, CFG) == "stationary"
    assert _nearest_speed_bucket(CFG.speed_bucket_ms.normal, CFG) == "normal"
    assert _nearest_speed_bucket(100.0, CFG) == "fast"  # far beyond fast -- still the nearest available


# -- Persistent identity (PRD §5.2: report every 12s, rotate every 15 min) --


def test_a_phone_does_not_report_again_before_its_next_interval():
    """The whole point of persistent identity: a phone that just reported
    does not show up again on the very next tick, because a real client
    reports on `report_interval_seconds`, not on the simulator's 2 s tick."""
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    first = swarm.generate({"Z05": zone_tick(n_in=1000, n_out=0)}, NOW)
    assert len(first) == round(1000 * CFG.penetration)

    again = swarm.generate({"Z05": zone_tick(n_in=1000, n_out=0)}, NOW + TICK)
    assert again == []


def test_a_steady_population_reuses_the_same_ephemeral_ids_next_interval():
    """This is the property the k-anonymity dedupe in app/mesh.py depends on:
    the *same* real phone reporting twice inside one aggregation window must
    dedupe to one reporter, which only happens if it reuses its ID."""
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    tick = zone_tick(n_in=1000, n_out=0)
    first_ids = {r.ephemeral_id for r in swarm.generate({"Z05": tick}, NOW)}

    interval = timedelta(seconds=CFG.report_interval_seconds)
    second_ids = {r.ephemeral_id for r in swarm.generate({"Z05": tick}, NOW + interval)}

    assert second_ids == first_ids


def test_ephemeral_id_rotates_after_the_rotation_window_but_not_before():
    swarm = MeshSwarm(CFG, np.random.default_rng(0), id_rotation_minutes=15)
    tick = zone_tick(n_in=1000, n_out=0)
    first_ids = {r.ephemeral_id for r in swarm.generate({"Z05": tick}, NOW)}

    interval = timedelta(seconds=CFG.report_interval_seconds)
    just_before_rotation = NOW + timedelta(minutes=15) - interval
    still_same = {r.ephemeral_id for r in swarm.generate({"Z05": tick}, just_before_rotation)}
    assert still_same == first_ids

    after_rotation = NOW + timedelta(minutes=15)
    rotated = {r.ephemeral_id for r in swarm.generate({"Z05": tick}, after_rotation)}
    assert rotated.isdisjoint(first_ids)
    assert len(rotated) == len(first_ids)


def test_distinct_reporters_over_an_aggregation_window_reflects_the_true_population_not_the_tick_count():
    """Regression for the bug this module used to have: minting a fresh
    ephemeral_id every simulator tick made a steady population of N real
    phones look like N * (window / tick) distinct reporters. Replaying many
    ticks across one 30 s mesh aggregation window at a *constant* occupancy
    must not inflate the distinct-reporter count tick over tick."""
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    tick = zone_tick(n_in=1000, n_out=0)
    expected = round(1000 * CFG.penetration)

    seen_ids: set[str] = set()
    ts = NOW
    window = timedelta(seconds=30)
    while ts < NOW + window:
        for r in swarm.generate({"Z05": tick}, ts):
            seen_ids.add(r.ephemeral_id)
        ts += TICK

    assert len(seen_ids) == expected


def test_pool_grows_when_occupancy_rises_without_re_reporting_existing_phones():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    small = round(500 * CFG.penetration)
    large = round(2000 * CFG.penetration)
    first_ids = {r.ephemeral_id for r in swarm.generate({"Z05": zone_tick(n_in=500)}, NOW)}
    assert len(first_ids) == small

    grown = swarm.generate({"Z05": zone_tick(n_in=2000)}, NOW + timedelta(milliseconds=1))
    assert len(grown) == large - small  # only the new joiners report; existing phones aren't due yet
    assert first_ids.isdisjoint({r.ephemeral_id for r in grown})


def test_pool_shrinks_when_occupancy_falls():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    swarm.generate({"Z05": zone_tick(n_in=1000)}, NOW)
    assert len(swarm._phones["Z05"]) == round(1000 * CFG.penetration)

    swarm.generate({"Z05": zone_tick(n_in=100)}, NOW + timedelta(milliseconds=1))
    assert len(swarm._phones["Z05"]) == round(100 * CFG.penetration)


def test_a_zone_that_drops_out_of_ticks_has_its_pool_discarded():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    swarm.generate({"Z05": zone_tick(n_in=1000)}, NOW)
    assert "Z05" in swarm._phones

    swarm.generate({"Z04": zone_tick(zone_id="Z04", n_in=100)}, NOW + TICK)
    assert "Z05" not in swarm._phones


def test_reset_clears_phone_identity():
    swarm = MeshSwarm(CFG, np.random.default_rng(0))
    tick = zone_tick(n_in=1000, n_out=0)
    first_ids = {r.ephemeral_id for r in swarm.generate({"Z05": tick}, NOW)}

    swarm.reset()
    assert swarm._phones == {}

    fresh_ids = {r.ephemeral_id for r in swarm.generate({"Z05": tick}, NOW)}
    assert fresh_ids.isdisjoint(first_ids)


# -- Largest-remainder splitting -------------------------------------------


def test_split_evenly_sums_exactly_to_the_total():
    result = _split_evenly(17, {"a": 1 / 3, "b": 1 / 3, "c": 1 / 3})
    assert sum(result.values()) == 17


def test_split_evenly_drops_zero_categories():
    result = _split_evenly(10, {"a": 1.0, "b": 0.0})
    assert "b" not in result
    assert result["a"] == 10


def test_split_evenly_of_zero_total_is_empty():
    assert _split_evenly(0, {"a": 1.0}) == {}
