"""The marshal's view of the venue (PRD §10.2) — `app/marshals.py`."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.marshals import PRESENCE_TTL, MarshalRoster, upstream_sources, zone_brief
from app.tasks import TaskStore

from .conftest import SCENARIO_PATH, build_pipeline


# ---------------------------------------------------------------------------
# Roster (PRD §10.2's fourth screen)
# ---------------------------------------------------------------------------


def test_a_marshal_appears_on_the_roster_by_reporting_in():
    roster = MarshalRoster()
    assert roster.list() == []
    roster.check_in("M-01", "Z05", name="A. Rane")
    listed = roster.list()
    assert [m.id for m in listed] == ["M-01"]
    assert listed[0].zone_id == "Z05" and listed[0].name == "A. Rane"


def test_a_heartbeat_without_a_name_does_not_erase_the_name():
    """The phone sends its name once and then beats every poll. Treating a
    later empty name as an update would blank the roster within a minute."""
    roster = MarshalRoster()
    roster.check_in("M-01", "Z05", name="A. Rane")
    moved = roster.check_in("M-01", "Z06")
    assert moved.name == "A. Rane"
    assert moved.zone_id == "Z06", "but the zone does update — that is the point of a heartbeat"


def test_a_marshal_who_stops_reporting_drops_off_rather_than_greying_out():
    """A roster exists to make a coverage gap visible. A marshal whose phone
    died still reads as coverage if they are still listed."""
    roster = MarshalRoster()
    roster.check_in("M-01", "Z05")
    roster.check_in("M-02", "Z04")
    roster._by_id["M-01"].last_seen = datetime.now(timezone.utc) - PRESENCE_TTL - timedelta(seconds=1)
    assert [m.id for m in roster.list()] == ["M-02"]


def test_open_task_counts_are_derived_not_stored():
    """`PATCH /v1/tasks/{id}` knows nothing about the roster, so a stored
    count would drift the first time a marshal completed something."""
    roster = MarshalRoster()
    tasks = TaskStore()
    roster.check_in("M-01", "Z05")
    first = tasks.assign("M-01", tasks.dispatch(zone_id="Z05", instruction="Hold the line"))
    tasks.assign("M-01", tasks.dispatch(zone_id="Z05", instruction="Open E3"))
    assert roster.list(tasks)[0].open_tasks == 2

    for status in ("accepted", "en_route", "on_site", "complete"):
        tasks.set_status(first.id, status)
    assert roster.list(tasks)[0].open_tasks == 1


def test_a_reset_clears_the_roster():
    """Shift-scoped like every other rehearsal record: a marshal marked
    present in a timeline the operator scrubbed away looks like coverage."""
    roster = MarshalRoster()
    roster.check_in("M-01", "Z05")
    roster.reset()
    assert roster.list() == []


# ---------------------------------------------------------------------------
# Upstream pressure (PRD §10.2's Zone Brief)
# ---------------------------------------------------------------------------


@pytest.fixture
def loaded_venue():
    """The darshan surge at t=25 min, where Z05 has a real crowd upstream."""
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    while engine.state.t_min < 25.0:
        pipeline.process(engine.to_observations(engine.step()))
    return pipeline


def test_upstream_pressure_is_what_is_coming_not_what_is_here(loaded_venue, twin, cfg):
    """§10.2's brief is "3,000 people will reach you in 6 minutes". The zone's
    own occupancy is not part of that number — a marshal can see that."""
    states = loaded_venue.store.latest
    sources = upstream_sources(twin, states, "Z05", cfg)

    assert sources, "the surge scenario has a crowd upstream of Z05 at t=25"
    assert "Z05" not in [s.zone_id for s in sources]
    assert "Z04" in [s.zone_id for s in sources], "Inner Approach feeds East Corridor"


def test_upstream_follows_the_pilgrimage_routing_not_bare_adjacency(loaded_venue, twin, cfg):
    """Adjacency would count the zone people are *leaving* as pressure heading
    toward them. Z06 is adjacent to Z05 and downstream of it, so it must not
    appear."""
    sources = upstream_sources(twin, loaded_venue.store.latest, "Z05", cfg)
    assert "Z06" not in [s.zone_id for s in sources]


def test_sources_are_ordered_by_when_they_arrive(loaded_venue, twin, cfg):
    sources = upstream_sources(twin, loaded_venue.store.latest, "Z05", cfg)
    assert [s.eta_min for s in sources] == sorted(s.eta_min for s in sources)


def test_eta_is_free_flow_walking_time_over_the_real_geometry(loaded_venue, twin, cfg):
    """Optimistic by construction, and deliberately so: a marshal told six
    minutes who gets eight has lost nothing."""
    sources = {s.zone_id: s for s in upstream_sources(twin, loaded_venue.store.latest, "Z05", cfg)}
    z04 = sources["Z04"]
    edge = twin.edge_between("Z04", "Z05") or twin.edge_between("Z05", "Z04")
    assert z04.distance_m == pytest.approx(edge.length_m, abs=0.05)
    assert z04.eta_min == pytest.approx(edge.length_m / cfg.twin.walking_speed / 60.0, abs=0.05)


def test_the_brief_headline_reads_the_way_the_prd_writes_it(loaded_venue, twin, cfg):
    brief = zone_brief(twin, loaded_venue.store.latest, "Z05", cfg)
    assert brief.upstream_people == sum(s.occupancy for s in brief.sources)
    assert brief.upstream_eta_min == brief.sources[0].eta_min, "the headline quotes the nearest source"
    assert "will reach you in" in brief.headline
    assert f"{brief.upstream_people:,}" in brief.headline


def test_the_headline_and_the_source_list_never_quote_different_numbers(loaded_venue, twin, cfg):
    """A headline reading "2 min" over a list reading "1.5 min" looks like two
    numbers, and a marshal has no way to tell which to trust."""
    brief = zone_brief(twin, loaded_venue.store.latest, "Z05", cfg)
    eta = brief.upstream_eta_min
    assert eta is not None
    if eta < 1:
        assert "under a minute" in brief.headline
    elif eta < 10:
        assert f"{eta:.1f} min" in brief.headline
    else:
        assert f"{eta:.0f} min" in brief.headline


def test_an_empty_venue_says_so_rather_than_reporting_zero_people(twin, cfg):
    """t=0: nobody anywhere. "Nothing heading toward you" and "0 people will
    reach you in 0 minutes" read very differently at arm's length."""
    engine, pipeline = build_pipeline(SCENARIO_PATH)
    pipeline.process(engine.to_observations(engine.step()))
    brief = zone_brief(twin, pipeline.store.latest, "Z05", cfg)
    assert brief.upstream_people == 0
    assert brief.upstream_eta_min is None
    assert "Nothing heading toward" in brief.headline


def test_the_brief_carries_the_zones_own_live_state_too(loaded_venue, twin, cfg):
    """One request, because a marshal on a phone at the barricade should not
    need two."""
    brief = zone_brief(twin, loaded_venue.store.latest, "Z05", cfg)
    assert brief.state.zone_id == "Z05"
    assert brief.state is loaded_venue.store.latest["Z05"]
