"""Privacy gate: dedupe, k-anonymity, differential privacy, retention (PRD §5.5)."""

from datetime import datetime, timedelta, timezone

import numpy as np
import pytest

from app.privacy import dedupe, dp_noise, kanon_gate, purge_stale
from app.schemas import MeshReport, Observation

NOW = datetime(2026, 8, 19, 12, 0, 0, tzinfo=timezone.utc)


def report(zone="Z05", eph="p1", motion="walking", speed="normal", ts=NOW) -> MeshReport:
    return MeshReport(zone_id=zone, motion_state=motion, speed_bucket=speed, ephemeral_id=eph, ts=ts)


# -- Dedupe ------------------------------------------------------------------


def test_dedupe_collapses_repeats_from_the_same_phone():
    reports = [report(eph="p1", ts=NOW), report(eph="p1", ts=NOW + timedelta(seconds=1))]
    assert len(dedupe(reports)) == 1


def test_dedupe_keeps_the_latest_report():
    older = report(eph="p1", motion="walking", ts=NOW)
    newer = report(eph="p1", motion="jostling", ts=NOW + timedelta(seconds=5))
    result = dedupe([older, newer])
    assert result == [newer]


def test_dedupe_is_per_zone_not_global():
    """The same phone can legitimately appear once per zone in one batch —
    e.g. a report queued just before a zone transition and one just after."""
    reports = [report(zone="Z04", eph="p1"), report(zone="Z05", eph="p1")]
    assert len(dedupe(reports)) == 2


def test_dedupe_leaves_distinct_phones_alone():
    reports = [report(eph="p1"), report(eph="p2"), report(eph="p3")]
    assert len(dedupe(reports)) == 3


# -- Retention -----------------------------------------------------------


def test_purge_drops_reports_older_than_the_cutoff():
    fresh = report(eph="p1", ts=NOW)
    stale = report(eph="p2", ts=NOW - timedelta(seconds=100))
    result = purge_stale([fresh, stale], now=NOW, max_age_seconds=30)
    assert result == [fresh]


def test_purge_keeps_a_report_exactly_at_the_boundary():
    boundary = report(eph="p1", ts=NOW - timedelta(seconds=30))
    assert purge_stale([boundary], now=NOW, max_age_seconds=30) == [boundary]


# -- k-anonymity ---------------------------------------------------------


def test_k_anon_blocks_a_thin_zone():
    reports = [report(eph=f"p{i}") for i in range(4)]
    assert kanon_gate(reports, k=5) is False


def test_k_anon_passes_at_exactly_k():
    reports = [report(eph=f"p{i}") for i in range(5)]
    assert kanon_gate(reports, k=5) is True


def test_k_anon_counts_distinct_reporters_not_raw_reports():
    """Undeduped input must not let one phone's retries fake the count —
    kanon_gate is meant to be called after dedupe, and does its own distinct
    count so it is safe even if a caller forgets."""
    reports = [report(eph="p1")] * 10
    assert kanon_gate(reports, k=5) is False


# -- Differential privacy -------------------------------------------------


def test_dp_noise_is_reproducible_given_a_seeded_generator():
    rng1 = np.random.default_rng(42)
    rng2 = np.random.default_rng(42)
    assert dp_noise(100, epsilon=1.0, rng=rng1) == dp_noise(100, epsilon=1.0, rng=rng2)


def test_dp_noise_has_the_documented_standard_deviation():
    """PRD §5.5: with epsilon=1.0, sensitivity 1, sigma = sqrt(2)/epsilon ~ 1.41.
    Checked statistically over a large sample against a wide but specific
    tolerance — this is a property of the Laplace(scale=1) distribution, not
    an incidental implementation detail."""
    rng = np.random.default_rng(7)
    samples = [dp_noise(0, epsilon=1.0, rng=rng) for _ in range(20_000)]
    observed_std = float(np.std(samples))
    assert observed_std == pytest.approx(2**0.5, rel=0.05)


def test_dp_noise_is_unbiased_in_expectation():
    rng = np.random.default_rng(11)
    samples = [dp_noise(500, epsilon=1.0, rng=rng) for _ in range(20_000)]
    assert sum(samples) / len(samples) == pytest.approx(500, abs=0.5)


def test_a_tighter_epsilon_budget_adds_more_noise():
    """Smaller epsilon = a stronger privacy guarantee = more noise. This is
    the parameter an operator would actually be tuning if they moved it."""
    rng = np.random.default_rng(3)
    loose = [abs(dp_noise(1000, epsilon=5.0, rng=rng) - 1000) for _ in range(5000)]
    tight = [abs(dp_noise(1000, epsilon=0.2, rng=rng) - 1000) for _ in range(5000)]
    assert sum(tight) / len(tight) > sum(loose) / len(loose)


# -- Coordinate stripping (schema-level, defence in depth) ----------------


def test_mesh_report_schema_has_no_coordinate_field():
    assert "lat" not in MeshReport.model_fields
    assert "lng" not in MeshReport.model_fields
    assert "lon" not in MeshReport.model_fields


def test_a_mesh_report_carrying_coordinates_is_rejected():
    with pytest.raises(Exception):
        MeshReport(zone_id="Z05", motion_state="walking", speed_bucket="normal", ephemeral_id="p1", lat=20.29, lng=85.84)


def test_observation_schema_has_no_coordinate_field():
    assert "lat" not in Observation.model_fields
    assert "lng" not in Observation.model_fields
