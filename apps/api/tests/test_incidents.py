"""Citizen/marshal incident reports — storage and status workflow (PRD §10.1).
AI clustering (PRD §8.3) is Phase 6; not exercised here by design."""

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
