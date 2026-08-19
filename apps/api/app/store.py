"""
In-process state store: the latest ZoneState per zone, a bounded history
ring buffer per zone (for /v1/zones/{id}/history, PRD §11.1), and the
observation ingest function every sensing lane goes through.

Fusing and *publishing* are separate steps here — `fuse_pending()` produces
this tick's kinematics, the risk engine scores them, and only then does
`commit()` write them to `latest` and to history. Keeping the order that way
means the history ring buffer holds fully scored states, so `/history` serves
charts of risk rather than of raw density, and the risk engine never sees a
half-finished version of the tick it is currently scoring.

Real weighted multi-modal fusion (PRD §5.6) lives in `app/fusion.py`; this
module just buffers observations by zone and hands them to it once per tick —
nothing here needs to change as sensing lanes are added, since
ingest_observations() is the one door every lane already calls.
"""

from __future__ import annotations

import math
from collections import defaultdict, deque
from datetime import datetime, timezone

from app.config import FusionConfig
from app.fusion import fuse_zone
from app.schemas import Observation, ZoneState
from app.sim.engine import TICK_SECONDS

HISTORY_SECONDS = 1800.0  # 30 min of *simulated* time, which is the API's max window


class Store:
    def __init__(self, zone_ids: list[str], fusion_cfg: FusionConfig, tick_seconds: float = TICK_SECONDS):
        self.zone_ids = zone_ids
        self.tick_seconds = tick_seconds
        self.fusion_cfg = fusion_cfg
        self._maxlen = math.ceil(HISTORY_SECONDS / tick_seconds)
        self.latest: dict[str, ZoneState] = {zid: ZoneState(zone_id=zid) for zid in zone_ids}
        self.history: dict[str, deque[ZoneState]] = {zid: deque(maxlen=self._maxlen) for zid in zone_ids}
        self._pending: dict[str, list[Observation]] = defaultdict(list)

    def clear(self) -> None:
        """Drops all fused state and history — used when the simulator
        resets or seeks, so stale pre-seek zone state doesn't linger."""
        self.latest = {zid: ZoneState(zone_id=zid) for zid in self.zone_ids}
        self.history = {zid: deque(maxlen=self._maxlen) for zid in self.zone_ids}
        self._pending.clear()

    def ingest_observations(self, observations: list[Observation]) -> None:
        """The one door every sensing lane uses (PRD §5.1). Buffers by zone;
        fuse_pending() collapses the buffer once per tick."""
        for obs in observations:
            self._pending[obs.zone_id].append(obs)

    def fuse_pending(self, ts: datetime | None = None) -> list[ZoneState]:
        """Collapse this tick's buffered observations into one ZoneState per
        zone that reported. Not published yet — see commit()."""
        ts = ts or datetime.now(timezone.utc)
        fused: list[ZoneState] = []
        for zone_id in self.zone_ids:
            obs_list = self._pending.pop(zone_id, [])
            if obs_list:
                fused.append(fuse_zone(zone_id, obs_list, ts, self.fusion_cfg))
        self._pending.clear()
        return fused

    def commit(self, states: list[ZoneState]) -> None:
        """Publish scored states as the current truth and append to history."""
        for state in states:
            self.latest[state.zone_id] = state
            self.history[state.zone_id].append(state)

    def history_window(self, zone_id: str, n: int | None = None) -> list[ZoneState]:
        hist = list(self.history.get(zone_id, []))
        return hist[-n:] if n else hist

    def ticks_for_window(self, seconds: float) -> int:
        """How many ring-buffer entries cover a given span of *simulated*
        time. The buffer is one entry per tick, so this is the only place the
        tick rate needs to be known to turn `?window=30m` into a slice."""
        return max(1, math.ceil(seconds / self.tick_seconds))
