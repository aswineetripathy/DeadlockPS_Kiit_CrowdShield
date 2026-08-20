"""Marshal task dispatch (PRD §11.2, §10.2) — `app/tasks.py`."""

from __future__ import annotations

import pytest

from app.tasks import TaskStore


def test_a_fan_out_dispatch_is_queued_for_the_zone_not_a_person():
    """An approved intervention knows the instruction and the zone the moment
    it fires, but not who will carry it out — so the task exists immediately
    and is claimed afterwards."""
    store = TaskStore()
    task = store.dispatch(zone_id="Z05", instruction="Make the corridor outbound-only", intervention_id="iv-1")
    assert task.marshal_id is None
    assert task.status == "issued"
    assert store.list(zone_id="Z05") == [task]


def test_a_task_can_be_addressed_to_a_named_marshal():
    store = TaskStore()
    task = store.assign("marshal-4", store.dispatch(zone_id="Z05", instruction="Hold Gate 3"))
    assert store.list(marshal_id="marshal-4") == [task]
    assert store.list(marshal_id="marshal-9") == []


def test_the_lifecycle_runs_forward_through_every_state():
    store = TaskStore()
    task = store.dispatch(zone_id="Z05", instruction="Open E3")
    for status in ("accepted", "en_route", "on_site", "complete"):
        assert store.set_status(task.id, status).status == status
    assert task.completed_at is not None


def test_a_task_cannot_be_rewound():
    """A marshal's phone is the least trustworthy place to decide what a valid
    transition is, and an audit trail that can move backwards is not one an
    inquiry can read."""
    store = TaskStore()
    task = store.dispatch(zone_id="Z05", instruction="Open E3")
    store.set_status(task.id, "on_site")
    with pytest.raises(ValueError):
        store.set_status(task.id, "accepted")
    with pytest.raises(ValueError):
        store.set_status(task.id, "on_site")  # repeating a state is not progress either
    assert task.status == "on_site"


def test_an_unknown_task_is_missing_rather_than_invalid():
    assert TaskStore().set_status("nope", "accepted") is None


def test_reset_clears_the_board():
    store = TaskStore()
    store.dispatch(zone_id="Z05", instruction="Open E3")
    store.reset()
    assert store.list() == []
