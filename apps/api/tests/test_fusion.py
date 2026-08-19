"""Multi-modal fusion: the weighted combination rule (PRD §5.6)."""

from datetime import datetime, timedelta, timezone

import pytest

from app.config import get_config
from app.fusion import fuse_zone
from app.schemas import Observation

NOW = datetime(2026, 8, 19, 12, 0, 0, tzinfo=timezone.utc)
CFG = get_config().fusion


def obs(**kw) -> Observation:
    base = dict(zone_id="Z05", source_id="test", modality="sim", ts=NOW, confidence=1.0, coverage=1.0)
    return Observation(**{**base, **kw})


# -- Weighting -----------------------------------------------------------


def test_a_single_source_fuses_to_itself():
    """The identity-passthrough case Phase 1/2 relied on must still hold —
    weighted average of one term is that term, regardless of its weight."""
    o = obs(density=3.2, velocity=(0.4, -0.1), speed_var=0.006, divergence=-0.002, confidence=0.6, coverage=0.3)
    z = fuse_zone("Z05", [o], NOW, CFG)
    assert z.density == pytest.approx(3.2)
    assert z.velocity == pytest.approx((0.4, -0.1))
    assert z.speed_var == pytest.approx(0.006)
    assert z.divergence == pytest.approx(-0.002)


def test_two_equally_confident_sources_average_evenly():
    a = obs(source_id="a", density=2.0)
    b = obs(source_id="b", density=4.0)
    z = fuse_zone("Z05", [a, b], NOW, CFG)
    assert z.density == pytest.approx(3.0)


def test_a_more_confident_source_pulls_the_average_toward_it():
    confident = obs(source_id="a", density=2.0, confidence=0.95)
    unsure = obs(source_id="b", density=8.0, confidence=0.2)
    z = fuse_zone("Z05", [confident, unsure], NOW, CFG)
    assert z.density < 5.0  # closer to the confident source than the midpoint


def test_low_coverage_downweights_a_source_the_same_way_low_confidence_does():
    """PRD §5.2: mesh's cold-start coverage problem is handled by downweighting
    in fusion, the same mechanism as low confidence — not a separate path."""
    full_coverage = obs(source_id="a", density=2.0, coverage=1.0)
    thin_mesh = obs(source_id="b", density=8.0, coverage=0.1)
    z = fuse_zone("Z05", [full_coverage, thin_mesh], NOW, CFG)
    assert z.density < 2.6  # thin mesh barely moves the average


def test_a_stale_observation_is_downweighted_by_its_age():
    fresh = obs(source_id="a", density=2.0, ts=NOW)
    stale = obs(source_id="b", density=8.0, ts=NOW - timedelta(seconds=90))  # 3 tau
    z = fuse_zone("Z05", [fresh, stale], NOW, CFG)
    assert z.density < 2.5  # e^-3 ~ 0.05 of stale's weight remains


def test_a_field_missing_from_one_source_is_not_zero_filled():
    """PRD §5.1: any subset may be present. A source silent on speed_var must
    not drag the fused value toward zero just by omission."""
    density_only = obs(source_id="a", density=2.0)  # no speed_var
    full = obs(source_id="b", density=4.0, speed_var=0.01)
    z = fuse_zone("Z05", [density_only, full], NOW, CFG)
    assert z.speed_var == pytest.approx(0.01)  # not (0.01+0)/2


def test_when_nothing_reports_a_field_it_stays_at_default():
    z = fuse_zone("Z05", [obs(density=2.0)], NOW, CFG)
    assert z.speed_var == 0.0
    assert z.divergence == 0.0


# -- The two Phase-2 additions get the same treatment ----------------------


def test_counterflow_and_throughflow_fuse_by_the_same_weighted_rule():
    a = obs(source_id="a", counterflow=0.2, throughflow=5.0)
    b = obs(source_id="b", counterflow=0.6, throughflow=9.0)
    z = fuse_zone("Z05", [a, b], NOW, CFG)
    assert z.counterflow_ratio == pytest.approx(0.4)
    assert z.throughflow == pytest.approx(7.0)


# -- Motion mix / jostle fraction -------------------------------------------


def test_motion_mix_fuses_and_renormalises():
    a = obs(source_id="a", motion_mix={"still": 0.2, "walking": 0.6, "jostling": 0.2})
    b = obs(source_id="b", motion_mix={"still": 0.2, "walking": 0.6, "jostling": 0.2})
    z = fuse_zone("Z05", [a, b], NOW, CFG)
    # PRD §6.1: J is read straight off the fused motion_mix.
    assert z.jostle_fraction == pytest.approx(0.2)


def test_motion_mix_renormalises_when_sources_disagree_on_categories():
    """Two already-normalised distributions, weighted-averaged key by key,
    do not themselves sum to 1 when the per-key weight totals differ -- the
    fuse has to renormalise at the end, not just average and trust it."""
    only_walking = obs(source_id="a", motion_mix={"walking": 1.0})
    only_jostling = obs(source_id="b", motion_mix={"jostling": 1.0})
    z = fuse_zone("Z05", [only_walking, only_jostling], NOW, CFG)
    assert z.jostle_fraction == pytest.approx(0.5)


def test_jostle_fraction_reflects_a_confidence_weighted_blend():
    calm = obs(source_id="a", motion_mix={"still": 0.8, "walking": 0.2, "jostling": 0.0}, confidence=0.2)
    jostling = obs(source_id="b", motion_mix={"still": 0.0, "walking": 0.2, "jostling": 0.8}, confidence=0.95)
    z = fuse_zone("Z05", [calm, jostling], NOW, CFG)
    assert z.jostle_fraction > 0.5  # dominated by the more confident, jostling-heavy source


# -- zone_confidence: independent-source combination ------------------------


def test_zone_confidence_combines_sources_as_independent():
    a = obs(source_id="a", confidence=0.5)
    b = obs(source_id="b", confidence=0.5)
    z = fuse_zone("Z05", [a, b], NOW, CFG)
    # 1 - (1-0.5)(1-0.5) = 0.75 -- two so-so sources are jointly more
    # convincing than either alone.
    assert z.confidence == pytest.approx(0.75)


def test_zone_confidence_of_a_single_source_is_its_own_confidence():
    z = fuse_zone("Z05", [obs(confidence=0.62)], NOW, CFG)
    assert z.confidence == pytest.approx(0.62)


def test_a_third_corroborating_source_raises_confidence_further():
    two = fuse_zone("Z05", [obs(source_id="a", confidence=0.6), obs(source_id="b", confidence=0.6)], NOW, CFG)
    three = fuse_zone(
        "Z05",
        [obs(source_id="a", confidence=0.6), obs(source_id="b", confidence=0.6), obs(source_id="c", confidence=0.6)],
        NOW,
        CFG,
    )
    assert three.confidence > two.confidence


# -- modalities_agree: the corroboration signal ------------------------------


def test_modalities_agree_when_mesh_and_vision_densities_are_close():
    mesh = obs(source_id="mesh", modality="mesh", density=3.0)
    vision = obs(source_id="cam-east-corridor", modality="vision", density=3.4)
    z = fuse_zone("Z05", [mesh, vision], NOW, CFG)
    assert z.modalities_agree is True


def test_modalities_disagree_when_mesh_and_vision_densities_diverge():
    mesh = obs(source_id="mesh", modality="mesh", density=1.0)
    vision = obs(source_id="cam-east-corridor", modality="vision", density=5.0)
    z = fuse_zone("Z05", [mesh, vision], NOW, CFG)
    assert z.modalities_agree is False


def test_modalities_agree_is_false_with_only_one_modality_present():
    """Nothing to agree with -- must not default to True by vacuous truth,
    since the alerting gate treats this flag as a positive corroboration
    signal, not an absence-of-contradiction signal."""
    z = fuse_zone("Z05", [obs(source_id="mesh", modality="mesh", density=3.0)], NOW, CFG)
    assert z.modalities_agree is False


def test_modalities_agree_is_false_when_sim_and_vision_both_present_but_no_mesh():
    """The formula is specifically mesh vs vision (PRD §5.6) -- sim
    corroborating vision is a different, weaker kind of agreement and is not
    what this flag measures."""
    sim = obs(source_id="sim", modality="sim", density=3.0)
    vision = obs(source_id="cam-east-corridor", modality="vision", density=3.0)
    z = fuse_zone("Z05", [sim, vision], NOW, CFG)
    assert z.modalities_agree is False


def test_two_zero_density_sources_trivially_agree():
    mesh = obs(source_id="mesh", modality="mesh", density=0.0)
    vision = obs(source_id="cam-east-corridor", modality="vision", density=0.0)
    z = fuse_zone("Z05", [mesh, vision], NOW, CFG)
    assert z.modalities_agree is True


# -- sources / occupancy -----------------------------------------------------


def test_sources_lists_every_distinct_source_id_sorted():
    z = fuse_zone(
        "Z05",
        [obs(source_id="sim"), obs(source_id="mesh"), obs(source_id="cam-east-corridor")],
        NOW,
        CFG,
    )
    assert z.sources == ["cam-east-corridor", "mesh", "sim"]


def test_occupancy_comes_from_whichever_source_reports_a_count():
    z = fuse_zone("Z05", [obs(source_id="a", density=2.0), obs(source_id="b", count=450)], NOW, CFG)
    assert z.occupancy == 450
