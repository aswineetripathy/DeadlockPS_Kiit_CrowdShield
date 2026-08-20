"""Citizen/marshal incident reports — storage and status workflow (PRD §10.1).
AI clustering (PRD §8.3) is Phase 6; not exercised here by design."""

import pytest

from app.incidents import IncidentStore
from app.schemas import IncidentCreate


def _report(**overrides) -> IncidentCreate:
    fields = {"zone_id": "Z05", "category": "crowd_surge", "reported_by_role": "citizen", "raw_text": "", "lang": "en"}
    fields.update(overrides)
    return IncidentCreate(**fields)


def test_creating_a_report_assigns_an_id_and_defaults():
    store = IncidentStore()
    incident = store.create(_report())
    assert incident.id
    assert incident.status == "new"
    assert incident.cluster_id is None
    assert incident.corroboration_count == 1


def test_list_returns_newest_first():
    store = IncidentStore()
    first = store.create(_report(raw_text="first"))
    second = store.create(_report(raw_text="second"))
    listed = store.list()
    assert [i.id for i in listed] == [second.id, first.id]


def test_status_transitions():
    store = IncidentStore()
    incident = store.create(_report())
    updated = store.set_status(incident.id, "acknowledged")
    assert updated.status == "acknowledged"
    assert updated.updated_at >= incident.reported_at
    resolved = store.set_status(incident.id, "resolved")
    assert resolved.status == "resolved"


def test_setting_status_of_an_unknown_incident_returns_none():
    assert IncidentStore().set_status("nope", "resolved") is None


def test_reset_clears_all_reports():
    store = IncidentStore()
    store.create(_report())
    store.reset()
    assert store.list() == []


def test_category_and_role_are_preserved_from_the_report():
    store = IncidentStore()
    incident = store.create(_report(category="barricade", reported_by_role="marshal", raw_text="fence down", lang="hi"))
    assert incident.category == "barricade"
    assert incident.reported_by_role == "marshal"
    assert incident.raw_text == "fence down"
    assert incident.lang == "hi"


# ---------------------------------------------------------------------------
# Clustering and the manual sensing lane (PRD §8.3) — added in Phase 6.
# ---------------------------------------------------------------------------

from datetime import datetime, timezone  # noqa: E402

from app.config import Config  # noqa: E402
from app.schemas import NormalisedReport  # noqa: E402

TS = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _cfg():
    return Config.load().ai.incidents


def _normalised(key="crowd_surge-east-corridor", category="crowd_surge", severity="urgent", source="ai"):
    return NormalisedReport(category=category, severity=severity, dedup_key=key, source=source)


def test_twelve_reports_of_the_same_thing_become_one_incident():
    """PRD §8.3's worked example, and the whole point of normalisation: an
    operator staring at twelve identical rows learns less than one row that
    says twelve people are reporting it."""
    store = IncidentStore(_cfg())
    incidents = [store.create(_report(), _normalised(), sim_t_min=1.0 + i * 0.1) for i in range(12)]

    assert len({i.id for i in incidents}) == 1
    assert len(store.list()) == 1
    assert store.list()[0].corroboration_count == 12


def test_different_things_in_the_same_zone_stay_separate():
    store = IncidentStore(_cfg())
    store.create(_report(), _normalised(key="crowd_surge-east-corridor"), sim_t_min=1.0)
    store.create(_report(category="barricade"), _normalised(key="barricade-down-east-corridor", category="barricade"), sim_t_min=1.0)
    assert len(store.list()) == 2


def test_the_same_thing_in_different_zones_stays_separate():
    store = IncidentStore(_cfg())
    store.create(_report(zone_id="Z05"), _normalised(), sim_t_min=1.0)
    store.create(_report(zone_id="Z04"), _normalised(), sim_t_min=1.0)
    assert len(store.list()) == 2


def test_a_cluster_closes_after_its_window():
    """A report ten minutes after the last one is a new event, not more of
    the old one — otherwise a zone accumulates a single ever-growing incident
    across an entire evening."""
    cfg = _cfg()
    store = IncidentStore(cfg)
    store.create(_report(), _normalised(), sim_t_min=1.0)
    store.create(_report(), _normalised(), sim_t_min=1.0 + cfg.cluster_window_minutes + 0.1)
    assert len(store.list()) == 2


def test_resolving_an_incident_ends_its_cluster():
    store = IncidentStore(_cfg())
    first = store.create(_report(), _normalised(), sim_t_min=1.0)
    store.set_status(first.id, "resolved")
    second = store.create(_report(), _normalised(), sim_t_min=1.5)
    assert second.id != first.id


def test_severity_ratchets_up_and_never_down():
    """Twelve people reporting the same thing is not weaker evidence than one,
    and a later calm-sounding report must not talk the record down."""
    store = IncidentStore(_cfg())
    incident = store.create(_report(), _normalised(severity="advisory"), sim_t_min=1.0)
    store.create(_report(), _normalised(severity="urgent"), sim_t_min=1.1)
    store.create(_report(), _normalised(severity="info"), sim_t_min=1.2)
    assert incident.severity == "urgent"


def test_a_marshal_joining_a_citizen_cluster_upgrades_who_reported_it():
    store = IncidentStore(_cfg())
    incident = store.create(_report(reported_by_role="citizen"), _normalised(), sim_t_min=1.0)
    store.create(_report(reported_by_role="marshal"), _normalised(), sim_t_min=1.1)
    assert incident.reported_by_role == "marshal"


def test_the_provenance_of_the_clustering_is_recorded():
    """"AI-clustered" and "grouped by dropdown" are different claims, and the
    incident says which one it is."""
    store = IncidentStore(_cfg())
    assert store.create(_report(), _normalised(source="ai"), sim_t_min=1.0).normalised_by == "ai"
    assert store.create(_report(zone_id="Z04"), _normalised(source="heuristic"), sim_t_min=1.0).normalised_by == "heuristic"


# -- The manual observation (PRD §8.3's "weighted into CRS") ----------------


def test_reports_below_the_corroboration_threshold_reach_no_sensor():
    """One person saying it is tight is not a measurement. The threshold is
    what stops a single report moving a public-safety score."""
    cfg = _cfg()
    store = IncidentStore(cfg)
    for i in range(cfg.min_reports_for_signal - 1):
        store.create(_report(), _normalised(), sim_t_min=1.0 + i * 0.1)
    assert store.manual_observations(TS, sim_t_min=1.5) == []


def test_a_corroborated_surge_becomes_a_manual_observation():
    cfg = _cfg()
    store = IncidentStore(cfg)
    for i in range(cfg.min_reports_for_signal):
        store.create(_report(), _normalised(), sim_t_min=1.0 + i * 0.1)

    observations = store.manual_observations(TS, sim_t_min=1.5)
    assert len(observations) == 1
    obs = observations[0]
    assert obs.modality == "manual" and obs.source_id == "reports" and obs.zone_id == "Z05"
    assert obs.confidence == cfg.confidence and obs.coverage == cfg.coverage


def test_a_report_carries_only_a_jostle_fraction():
    """The load-bearing restraint. A crowd cannot report its own density in
    persons per square metre; deriving one from a headcount of complaints
    would be inventing a measurement. What people *can* report is being packed
    in and pushed, which is J — a first-class CRS factor."""
    cfg = _cfg()
    store = IncidentStore(cfg)
    for i in range(cfg.min_reports_for_signal):
        store.create(_report(), _normalised(), sim_t_min=1.0 + i * 0.1)

    obs = store.manual_observations(TS, sim_t_min=1.5)[0]
    assert obs.motion_mix is not None and obs.motion_mix["jostling"] > 0
    assert obs.density is None and obs.count is None and obs.velocity is None
    assert obs.speed_var is None and obs.divergence is None and obs.throughflow is None


def test_the_jostle_fraction_scales_with_corroboration_to_prd_8_3s_twelve():
    cfg = _cfg()
    store = IncidentStore(cfg)
    for i in range(cfg.reports_for_full_jostle):
        store.create(_report(), _normalised(), sim_t_min=1.0 + i * 0.05)
    assert store.manual_observations(TS, sim_t_min=1.8)[0].motion_mix["jostling"] == pytest.approx(1.0)


def test_only_a_surge_report_carries_a_crowd_dynamics_signal():
    """A barricade report matters at least as much, but what it describes is a
    passage state the twin models directly — mapping it onto jostle would be
    putting a number where an observation does not exist."""
    cfg = _cfg()
    store = IncidentStore(cfg)
    for i in range(cfg.min_reports_for_signal):
        store.create(_report(category="barricade"),
                     _normalised(key="barricade-down", category="barricade"), sim_t_min=1.0 + i * 0.1)
    assert store.manual_observations(TS, sim_t_min=1.5) == []


def test_the_signal_stops_when_the_incident_is_resolved_or_goes_stale():
    cfg = _cfg()
    store = IncidentStore(cfg)
    for i in range(cfg.min_reports_for_signal):
        incident = store.create(_report(), _normalised(), sim_t_min=1.0 + i * 0.1)

    assert store.manual_observations(TS, sim_t_min=1.5)
    assert store.manual_observations(TS, sim_t_min=1.5 + cfg.cluster_window_minutes + 1) == []
    store.set_status(incident.id, "resolved")
    assert store.manual_observations(TS, sim_t_min=1.5) == []


def test_clusters_are_reportable():
    cfg = _cfg()
    store = IncidentStore(cfg)
    for i in range(4):
        store.create(_report(), _normalised(), sim_t_min=1.0 + i * 0.1)
    clusters = store.clusters()
    assert clusters[0]["reports"] == 4 and clusters[0]["zone_id"] == "Z05"
