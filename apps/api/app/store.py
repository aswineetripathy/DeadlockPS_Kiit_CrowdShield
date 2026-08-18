"""
In-process state store: the latest ZoneState per zone, a bounded history
ring buffer per zone (for /v1/zones/{id}/history, PRD §11.1), and the
observation ingest function every sensing lane goes through.

Phase 1 has exactly one source per zone (the simulator), so fusion here is
an identity passthrough — the single Observation IS the ZoneState's
kinematics. Phase 3 replaces `_fuse_zone` with the real weighted multi-modal
fusion (PRD §5.6); nothing outside this function needs to change when it does,
since ingest_observations() is the one door every lane already calls.
"""

from __future__ import annotations

from collections import defaultdict, deque
from datetime import datetime, timezone

from app.schemas import Observation, ZoneState

HISTORY_MAXLEN = 900  # 900 ticks * 2s = 30 min at the default tick rate


class Store:
    def __init__(self, zone_ids: list[str]):
        self.zone_ids = zone_ids
        self.latest: dict[str, ZoneState] = {zid: ZoneState(zone_id=zid) for zid in zone_ids}
        self.history: dict[str, deque[ZoneState]] = {zid: deque(maxlen=HISTORY_MAXLEN) for zid in zone_ids}
        self._pending: dict[str, list[Observation]] = defaultdict(list)

    def clear(self) -> None:
        """Drops all fused state and history — used when the simulator
        resets or seeks, so stale pre-seek zone state doesn't linger."""
        self.latest = {zid: ZoneState(zone_id=zid) for zid in self.zone_ids}
        self.history = {zid: deque(maxlen=HISTORY_MAXLEN) for zid in self.zone_ids}
        self._pending.clear()

    def ingest_observations(self, observations: list[Observation]) -> None:
        """The one door every sensing lane uses (PRD §5.1). Buffers by zone;
        call flush_tick() to fuse and publish once per tick."""
        for obs in observations:
            self._pending[obs.zone_id].append(obs)

    def flush_tick(self, ts: datetime | None = None) -> list[ZoneState]:
        ts = ts or datetime.now(timezone.utc)
        updated: list[ZoneState] = []
        for zone_id in self.zone_ids:
            obs_list = self._pending.pop(zone_id, [])
            if not obs_list:
                continue
            state = self._fuse_zone(zone_id, obs_list, ts)
            self.latest[zone_id] = state
            self.history[zone_id].append(state)
            updated.append(state)
        self._pending.clear()
        return updated

    @staticmethod
    def _fuse_zone(zone_id: str, obs_list: list[Observation], ts: datetime) -> ZoneState:
        """Phase 1 placeholder fusion — see module docstring."""
        primary = obs_list[-1]
        return ZoneState(
            zone_id=zone_id,
            ts=ts,
            density=primary.density or 0.0,
            velocity=primary.velocity or (0.0, 0.0),
            speed_var=primary.speed_var or 0.0,
            divergence=primary.divergence or 0.0,
            occupancy=primary.count or 0,
            confidence=primary.confidence,
            modalities_agree=len({o.modality for o in obs_list}) > 1,
            sources=[o.source_id for o in obs_list],
        )

    def history_window(self, zone_id: str, n: int | None = None) -> list[ZoneState]:
        hist = list(self.history.get(zone_id, []))
        return hist[-n:] if n else hist
