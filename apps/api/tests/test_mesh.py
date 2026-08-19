"""Lane A adapter: raw phone reports -> privacy-gated Observations (PRD §5.2)."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.config import get_config
from app.mesh import MeshAdapter, aggregate_zone
from app.schemas import MeshReport

NOW = datetime(2026, 8, 19, 12, 0, 0, tzinfo=timezone.utc)
CFG = get_config()


def report(zone="Z05", eph="p1", motion="walking", speed="normal", ts=NOW) -> MeshReport:
    return MeshReport(zone_id=zone, motion_state=motion, speed_bucket=speed, ephemeral_id=eph, ts=ts)


def phones(n, zone="Z05", motion="walking", speed="normal", ts=NOW) -> list[MeshReport]:
    return [report(zone=zone, eph=f"p{i}", motion=motion, speed=speed, ts=ts) for i in range(n)]


# -- k-anonymity end to end --------------------------------------------------


def test_a_thin_zone_publishes_nothing():
    reports = phones(4)
    assert aggregate_zone("Z05", reports, 720.0, CFG.mesh, k=5, epsilon=1.0) is None


def test_a_zone_at_k_publishes():
    reports = phones(5)
    obs = aggregate_zone("Z05", reports, 720.0, CFG.mesh, k=5, epsilon=1.0, rng=np.random.default_rng(1))
    assert obs is not None
    assert obs.zone_id == "Z05" and obs.source_id == "mesh" and obs.modality == "mesh"


def test_a_duplicate_burst_from_one_phone_does_not_fake_its_way_past_k():
    """4 real phones, one of them retrying 10x, must still read as 4 distinct
    reporters and stay suppressed below k=5."""
    reports = phones(4) + [report(eph="p0", ts=NOW + timedelta(seconds=1))] * 10
    assert aggregate_zone("Z05", reports, 720.0, CFG.mesh, k=5, epsilon=1.0) is None


# -- Extrapolation ------------------------------------------------------------


def test_count_extrapolates_reporters_by_the_inverse_of_penetration():
    rng = np.random.default_rng(0)
    reports = phones(120)
    obs = aggregate_zone("Z05", reports, 720.0, CFG.mesh, k=5, epsilon=1.0, rng=rng)
    # 120 reporters / 0.12 penetration ~= 1000, plus small DP noise.
    assert obs.count == pytest.approx(1000, abs=30)


def test_density_is_extrapolated_count_over_area():
    """density = extrapolated_reporters / area, computed from the same
    unrounded extrapolation as `count` -- density is not derived from the
    rounded display integer, so it only agrees with count/area to within
    the rounding step, not exactly."""
    rng = np.random.default_rng(0)
    reports = phones(120)
    obs = aggregate_zone("Z05", reports, 720.0, CFG.mesh, k=5, epsilon=1.0, rng=rng)
    assert obs.density * 720.0 == pytest.approx(obs.count, abs=0.5)


def test_coverage_is_the_configured_penetration():
    obs = aggregate_zone("Z05", phones(10), 720.0, CFG.mesh, k=5, epsilon=1.0, rng=np.random.default_rng(0))
    assert obs.coverage == pytest.approx(CFG.mesh.penetration)


# -- Motion mix ----------------------------------------------------------


def test_motion_mix_is_the_empirical_fraction_of_reporters():
    reports = [report(eph=f"j{i}", motion="jostling") for i in range(6)] + [
        report(eph=f"w{i}", motion="walking") for i in range(4)
    ]
    obs = aggregate_zone("Z05", reports, 720.0, CFG.mesh, k=5, epsilon=1.0, rng=np.random.default_rng(0))
    assert obs.motion_mix["jostling"] == pytest.approx(0.6)
    assert obs.motion_mix["walking"] == pytest.approx(0.4)
    assert sum(obs.motion_mix.values()) == pytest.approx(1.0)


def test_a_uniformly_jostling_zone_reads_high_jostle_fraction():
    reports = [report(eph=f"p{i}", motion="jostling") for i in range(20)]
    obs = aggregate_zone("Z05", reports, 720.0, CFG.mesh, k=5, epsilon=1.0, rng=np.random.default_rng(0))
    assert obs.motion_mix["jostling"] == pytest.approx(1.0)


# -- Speed variance: mesh's own turbulence proxy -----------------------------


def test_uniform_speed_reports_have_zero_variance():
    reports = [report(eph=f"p{i}", speed="normal") for i in range(10)]
    obs = aggregate_zone("Z05", reports, 720.0, CFG.mesh, k=5, epsilon=1.0, rng=np.random.default_rng(0))
    assert obs.speed_var == pytest.approx(0.0)


def test_a_mix_of_stationary_and_fast_reporters_reads_positive_variance():
    """The mechanical signature of a zone that's half stuck, half surging --
    exactly the case a mean-only estimate would miss."""
    reports = [report(eph=f"s{i}", speed="stationary") for i in range(10)] + [
        report(eph=f"f{i}", speed="fast") for i in range(10)
    ]
    obs = aggregate_zone("Z05", reports, 720.0, CFG.mesh, k=5, epsilon=1.0, rng=np.random.default_rng(0))
    assert obs.speed_var > 0.5


# -- What mesh honestly does not report --------------------------------------


def test_mesh_never_reports_velocity_or_divergence():
    obs = aggregate_zone("Z05", phones(10), 720.0, CFG.mesh, k=5, epsilon=1.0, rng=np.random.default_rng(0))
    assert obs.velocity is None
    assert obs.divergence is None


def test_the_ephemeral_id_never_appears_on_the_published_observation():
    obs = aggregate_zone("Z05", phones(10), 720.0, CFG.mesh, k=5, epsilon=1.0, rng=np.random.default_rng(0))
    assert obs.ephemeral_id is None


# -- MeshAdapter: cross-tick pooling and windowing ---------------------------


def test_reports_below_the_report_interval_still_pool_toward_k():
    """A phone reports every 12s (PRD §5.2); the pipeline ticks every 2s. The
    adapter has to keep reports live across several ticks, not just the one
    they arrived in, or a real deployment could never reach k."""
    adapter = MeshAdapter(cfg=CFG.mesh, k_anonymity=5, dp_epsilon=1.0)
    for i in range(5):
        adapter.ingest([report(eph=f"p{i}", ts=NOW)])
    obs_list = adapter.aggregate(["Z05"], NOW + timedelta(seconds=4), {"Z05": 720.0}, np.random.default_rng(0))
    assert len(obs_list) == 1


def test_reports_older_than_the_aggregation_window_age_out():
    adapter = MeshAdapter(cfg=CFG.mesh, k_anonymity=5, dp_epsilon=1.0)
    old_ts = NOW - timedelta(seconds=CFG.mesh.aggregation_window_seconds + 10)
    for i in range(10):
        adapter.ingest([report(eph=f"p{i}", ts=old_ts)])
    obs_list = adapter.aggregate(["Z05"], NOW, {"Z05": 720.0}, np.random.default_rng(0))
    assert obs_list == []


def test_reset_drops_every_pending_report():
    adapter = MeshAdapter(cfg=CFG.mesh, k_anonymity=5, dp_epsilon=1.0)
    adapter.ingest(phones(10))
    adapter.reset()
    obs_list = adapter.aggregate(["Z05"], NOW, {"Z05": 720.0}, np.random.default_rng(0))
    assert obs_list == []


def test_status_reports_suppressed_and_reporting_zones():
    adapter = MeshAdapter(cfg=CFG.mesh, k_anonymity=5, dp_epsilon=1.0)
    adapter.ingest(phones(10, zone="Z05"))
    adapter.ingest(phones(2, zone="Z04"))
    adapter.aggregate(["Z04", "Z05"], NOW, {"Z04": 11000.0, "Z05": 720.0}, np.random.default_rng(0))
    status = adapter.status
    assert status.reporting_zones == ["Z05"]
    assert status.suppressed_zones == ["Z04"]
    assert status.distinct_reporters == 10
    assert status.k_anonymity == 5 and status.dp_epsilon == pytest.approx(1.0)


def test_status_before_any_aggregation_is_empty_not_an_error():
    adapter = MeshAdapter(cfg=CFG.mesh, k_anonymity=5, dp_epsilon=1.0)
    status = adapter.status
    assert status.reporting_zones == [] and status.suppressed_zones == []
