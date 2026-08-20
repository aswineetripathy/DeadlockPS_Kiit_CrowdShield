"""
The marshal's view of the venue (PRD §10.2) — Phase 7's backend half.

Two things a marshal's phone needs that nothing else in the system provides:

- **The roster.** Who is on duty and roughly where. This is the one record in
  CrowdShield that names an individual, and it is a deliberate exception, not
  an oversight: everywhere else the rule is that no person is identifiable
  (PRD §12.1), because the people being sensed did not sign up to be. A
  marshal is on shift, carrying a venue id, and §10.2's Roster exists so
  coverage gaps are visible. Presence is still zone-level — the schema has no
  field a coordinate could live in — and still ephemeral.

- **Upstream pressure.** §10.2's Zone Brief is not "your zone is at 3.4 p/m²",
  which a marshal standing in it can see perfectly well. It is *"3,000 people
  will reach you in 6 minutes"* — the wave behind the wall, which they cannot.

The upstream walk reuses `INBOUND_NEXT`, the simulator's own pilgrimage
routing, rather than the twin's undirected adjacency. That matters: adjacency
would count the zone people are *leaving* as pressure heading toward them.
`INBOUND_NEXT` is where the crowd is actually trying to go, which is the same
map `app/interventions.py` reasons about upstream with, so a marshal's brief
and the operator's intervention options describe the same venue.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional

from app.config import Config
from app.schemas import Marshal, UpstreamSource, ZoneBrief, ZoneState
from app.sim.engine import INBOUND_NEXT
from app.tasks import TaskStore
from app.twin import Twin

#: How far back up the inbound routing to look. Three legs covers the whole
#: entry-to-sanctum chain in this venue without reporting a crowd still at the
#: gates as though it were about to arrive.
UPSTREAM_HOPS = 3

#: A marshal who has not reported in for this long drops off the roster.
#: Their phone checks in on every foreground poll, so silence this long means
#: the app is closed or the phone is off — either way, not someone an operator
#: should count as covering a zone.
PRESENCE_TTL = timedelta(minutes=5)


class MarshalRoster:
    """Who is on duty, and where they last reported in from.

    In-memory and rehearsal-scoped, like `TaskStore` and `IncidentStore` — a
    shift roster that survived a scenario reset would be describing a venue
    that no longer exists.
    """

    def __init__(self) -> None:
        self._by_id: dict[str, Marshal] = {}

    def reset(self) -> None:
        self._by_id.clear()

    def check_in(self, marshal_id: str, zone_id: Optional[str], name: str = "") -> Marshal:
        """Register or refresh one marshal. Name is kept from the first
        check-in that supplied one, so a later heartbeat with an empty name
        does not erase it."""
        existing = self._by_id.get(marshal_id)
        marshal = Marshal(
            id=marshal_id,
            name=name or (existing.name if existing else ""),
            zone_id=zone_id,
            last_seen=datetime.now(timezone.utc),
        )
        self._by_id[marshal_id] = marshal
        return marshal

    def get(self, marshal_id: str) -> Optional[Marshal]:
        return self._by_id.get(marshal_id)

    def list(self, tasks: Optional[TaskStore] = None, now: Optional[datetime] = None) -> list[Marshal]:
        """The live roster, stalest entries dropped, with each marshal's open
        task count filled in from the task store.

        The count is computed here rather than stored because a task's status
        changes through `PATCH /v1/tasks/{id}`, which knows nothing about the
        roster; deriving it means the two can never disagree.
        """
        now = now or datetime.now(timezone.utc)
        live = [m for m in self._by_id.values() if now - m.last_seen <= PRESENCE_TTL]
        if tasks is not None:
            for marshal in live:
                marshal.open_tasks = sum(
                    1 for t in tasks.list(marshal_id=marshal.id) if t.status != "complete"
                )
        return sorted(live, key=lambda m: (m.zone_id or "", m.id))


# ---------------------------------------------------------------------------
# Upstream pressure (PRD §10.2's Zone Brief)
# ---------------------------------------------------------------------------


def _feeders() -> dict[str, list[str]]:
    """Reverse of the venue's inbound routing: who sends people here."""
    rev: dict[str, list[str]] = {}
    for src, dests in INBOUND_NEXT.items():
        for dest in dests:
            rev.setdefault(dest, []).append(src)
    return rev


def _upstream_paths(zone_id: str, hops: int) -> dict[str, list[str]]:
    """Each upstream zone, with the path back to `zone_id` it feeds along.

    Breadth-first, so a zone reachable by two routes is recorded at its
    *shortest* one — the earliest its people could arrive, which is the
    number a marshal needs to plan against.
    """
    feeders = _feeders()
    paths: dict[str, list[str]] = {}
    frontier = [(zone_id, [zone_id])]
    for _ in range(hops):
        nxt: list[tuple[str, list[str]]] = []
        for current, path in frontier:
            for feeder in feeders.get(current, []):
                if feeder == zone_id or feeder in paths:
                    continue
                paths[feeder] = [feeder, *path]
                nxt.append((feeder, [feeder, *path]))
        frontier = nxt
        if not frontier:
            break
    return paths


def _path_length_m(twin: Twin, path: list[str]) -> float:
    """Walking distance along a path of zones, via the passages between them.

    A missing edge contributes nothing rather than raising: `INBOUND_NEXT` is
    routing intent and the twin is geometry, and a brief is not the place to
    discover they disagree. The distance is then an underestimate, which
    reports the crowd as arriving *sooner* — the safe direction to be wrong in.
    """
    metres = 0.0
    for first, second in zip(path, path[1:]):
        edge = twin.edge_between(first, second) or twin.edge_between(second, first)
        if edge is not None:
            metres += edge.length_m
    return metres


def upstream_sources(
    twin: Twin,
    states: dict[str, ZoneState],
    zone_id: str,
    cfg: Config,
    hops: int = UPSTREAM_HOPS,
) -> list[UpstreamSource]:
    """Who is heading toward `zone_id`, how many, and how soon.

    ETA is free-flow walking time over the path length. That is optimistic by
    construction — a dense crowd walks slower than 1.34 m/s — and optimistic
    is the right bias here: a marshal told "six minutes" who gets eight has
    lost nothing, and one told "eight" who gets six has lost everything.
    """
    speed = cfg.twin.walking_speed
    sources: list[UpstreamSource] = []
    for upstream_id, path in _upstream_paths(zone_id, hops).items():
        state = states.get(upstream_id)
        if state is None or state.occupancy <= 0:
            continue
        distance = _path_length_m(twin, path)
        sources.append(
            UpstreamSource(
                zone_id=upstream_id,
                zone_name=twin.zone(upstream_id).name if upstream_id in twin.zones else upstream_id,
                occupancy=state.occupancy,
                level=state.level,
                distance_m=round(distance, 1),
                eta_min=round(distance / speed / 60.0, 1) if speed > 0 else 0.0,
            )
        )
    return sorted(sources, key=lambda s: s.eta_min)


def _headline(people: int, eta_min: Optional[float], zone_name: str) -> str:
    """PRD §10.2's sentence, and nothing more elaborate than it.

    Said plainly because it is read on a phone, at arm's length, by someone
    who is also watching a crowd.
    """
    if people <= 0 or eta_min is None:
        return f"Nothing heading toward {zone_name} right now."
    # Same precision as the `eta_min` field beside it: a headline reading
    # "2 min" over a source list reading "1.5 min" looks like two different
    # numbers, and a marshal has no way to tell which one to trust.
    if eta_min < 1:
        minutes = "under a minute"
    elif eta_min < 10:
        minutes = f"{eta_min:.1f} min"
    else:
        minutes = f"{eta_min:.0f} min"
    return f"{people:,} people will reach you in {minutes}."


def zone_brief(
    twin: Twin,
    states: dict[str, ZoneState],
    zone_id: str,
    cfg: Config,
    hops: int = UPSTREAM_HOPS,
) -> ZoneBrief:
    """The whole §10.2 brief for one zone."""
    sources = upstream_sources(twin, states, zone_id, cfg, hops)
    people = sum(s.occupancy for s in sources)
    eta = sources[0].eta_min if sources else None
    name = twin.zone(zone_id).name if zone_id in twin.zones else zone_id
    return ZoneBrief(
        zone_id=zone_id,
        zone_name=name,
        state=states[zone_id],
        upstream_people=people,
        upstream_eta_min=eta,
        sources=sources,
        headline=_headline(people, eta, name),
    )


__all__ = [
    "MarshalRoster",
    "PRESENCE_TTL",
    "UPSTREAM_HOPS",
    "upstream_sources",
    "zone_brief",
]
