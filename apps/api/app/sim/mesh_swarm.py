"""
Synthetic phone swarm — Lane A driven by the simulator's own crowd, for
demo and replay when there is no real device fleet.

PRD §3's Phase 3 cut-line ladder names exactly this fallback at its most
conservative rung: "simulator emits `modality='mesh'` observations instead."
This module does that, but through every real door rather than as a bypass:
it samples a synthetic phone population from the CTM's ground-truth occupancy
and motion mixture, submits genuine `MeshReport`s, and lets `app/mesh.py`'s
k-anonymity gate, DP noise, and aggregation run exactly as they would against
a real fleet. A thin zone below k=5 phones is suppressed here exactly as it
would be in production — this module has no privileged path around that gate.

**Why sampling from the CTM's ground truth is honest, not circular.** The
simulator's occupancy and motion_mix are the same "world" the sim lane's own
`modality="sim"` Observations already describe — Lane C is not being asked to
validate itself here. What this module adds is the *sampling and reporting
process* a real mesh deployment would have: only `penetration` fraction of
that true population reports, each report is a coarse three-state motion
category and a coarse speed bucket rather than an exact velocity, and the
whole thing still has to clear k-anonymity before it is published. Fusion
then combines this (lossy, privacy-gated) mesh signal with the sim's own
exact Observation the same way it would combine a real mesh deployment with
real vision — the corroboration the exit gate checks for is real corroboration
between two different derivations of the same crowd, not two copies of one.

**Phone identity persists, exactly like PRD §5.2's real client.** A phone
does not forget who it is between ticks: this module keeps one synthetic
`_Phone` per estimated device, which reports on the same `report_interval_seconds`
cadence a real client uses (not once per simulator tick) and rotates its
`ephemeral_id` on `PrivacyConfig.id_rotation_minutes`, not sooner. This
matters beyond fidelity — `app/mesh.py`'s k-anonymity dedupe counts *distinct*
`ephemeral_id`s in a window, so a swarm that minted a fresh ID every 2-second
tick would report the same handful of real people as a new "distinct reporter"
on every tick they remained in a zone, inflating the reporter count (and the
extrapolated headcount and density derived from it) by roughly
`aggregation_window_seconds / tick_seconds` — an order of magnitude, silently,
in a way that also poisons `modalities_agree` since mesh density would never
match vision's. Persistent identity is what makes the synthetic swarm's
numbers, and the corroboration they feed, actually mean what they claim to.

The population an occupied zone's pool draws from tracks occupancy each tick
(phones join as people arrive, leave — chosen at random, since no individual
identity is tracked upstream of this module — as people do); a newly-joined
phone reports immediately, exactly as `test_phone_count_matches_penetration_of_true_occupancy`
expects of a freshly-constructed swarm's first call.

**Speed-bucket assignment.** `still`/`jostling` phones report `stationary` —
PRD §5.2 defines jostling as "high-energy movement *without progress*", so a
jostling phone's GPS-derived zone-transition speed is, correctly, near zero;
the accelerometer signal that makes it jostling rather than still is not
something speed_bucket (a *displacement* measure) can see. `walking` phones
report whichever bucket is closest to the zone's actual mean speed this tick,
so a congested-but-still-moving zone reports `slow` rather than `normal`.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional
from uuid import uuid4

import numpy as np

from app.config import MeshConfig
from app.schemas import MeshReport, MotionState, SpeedBucket
from app.sim.engine import ZoneTick

_STATIONARY_STATES = ("still", "jostling")


@dataclass
class _Phone:
    """One synthetic device's persistent identity and schedule. Nothing here
    is ever read outside this module — a `MeshReport` carries `ephemeral_id`
    and nothing else identifying, same as a real phone's."""

    ephemeral_id: str
    rotate_at: datetime
    next_report_at: datetime


def _nearest_speed_bucket(speed_ms: float, cfg: MeshConfig) -> SpeedBucket:
    buckets: list[tuple[SpeedBucket, float]] = [
        ("stationary", cfg.speed_bucket_ms.stationary),
        ("slow", cfg.speed_bucket_ms.slow),
        ("normal", cfg.speed_bucket_ms.normal),
        ("fast", cfg.speed_bucket_ms.fast),
    ]
    return min(buckets, key=lambda b: abs(b[1] - speed_ms))[0]


def _split_evenly(total: int, weights: dict[str, float]) -> dict[str, int]:
    """Divide `total` whole phones across categories in proportion to
    `weights` (a distribution summing to ~1), largest-remainder method so the
    parts always sum to exactly `total` — a plain round() per category can
    over- or under-count by a phone or two."""
    if total <= 0 or not weights:
        return {}
    raw = {k: total * w for k, w in weights.items()}
    floors = {k: math.floor(v) for k, v in raw.items()}
    remainder = total - sum(floors.values())
    order = sorted(raw, key=lambda k: raw[k] - floors[k], reverse=True)
    for k in order[:remainder]:
        floors[k] += 1
    return {k: v for k, v in floors.items() if v > 0}


@dataclass
class MeshSwarm:
    cfg: MeshConfig
    rng: Optional[np.random.Generator] = None
    id_rotation_minutes: float = 15.0
    _phones: dict[str, list[_Phone]] = field(default_factory=dict, init=False, repr=False)

    def __post_init__(self) -> None:
        self._rng = self.rng or np.random.default_rng()

    def reset(self) -> None:
        """Drop every synthetic phone's identity and report/rotation
        schedule — called alongside every other pipeline component on a
        simulator seek/reset, so a replay starts from a fresh population
        rather than phones whose clocks are stale relative to the new
        timeline."""
        self._phones.clear()

    def generate(self, ticks: dict[str, ZoneTick], ts: datetime) -> list[MeshReport]:
        """One tick's worth of synthetic phone reports across every zone
        with occupants. A zone with zero occupancy naturally keeps no phones
        — there is nothing to sample from — and a zone that drops out of
        `ticks` entirely has its pool discarded rather than left to go stale."""
        for zone_id in [z for z in self._phones if z not in ticks]:
            del self._phones[zone_id]

        reports: list[MeshReport] = []
        for zone_id, zt in ticks.items():
            total = zt.occupancy_inbound + zt.occupancy_outbound
            target = round(total * self.cfg.penetration)
            reports.extend(self._zone_reports(zone_id, zt, target, ts))
        return reports

    def _zone_reports(self, zone_id: str, zt: ZoneTick, target: int, ts: datetime) -> list[MeshReport]:
        pool = self._phones.setdefault(zone_id, [])
        self._resize_pool(pool, target, ts)

        due = [p for p in pool if ts >= p.next_report_at]
        if not due:
            return []

        walking_speed_bucket = _nearest_speed_bucket(math.hypot(*zt.velocity), self.cfg)
        motion_states = self._assign_motion_states(len(due), zt.motion_mix)
        report_interval = timedelta(seconds=self.cfg.report_interval_seconds)
        rotation_window = timedelta(minutes=self.id_rotation_minutes)

        reports = []
        for phone, motion_state in zip(due, motion_states):
            if ts >= phone.rotate_at:
                phone.ephemeral_id = uuid4().hex
                phone.rotate_at = ts + rotation_window
            speed_bucket: SpeedBucket = "stationary" if motion_state in _STATIONARY_STATES else walking_speed_bucket
            reports.append(
                MeshReport(
                    zone_id=zone_id,
                    motion_state=motion_state,  # type: ignore[arg-type]
                    speed_bucket=speed_bucket,
                    ephemeral_id=phone.ephemeral_id,
                    ts=ts,
                )
            )
            phone.next_report_at = ts + report_interval
        return reports

    def _resize_pool(self, pool: list[_Phone], target: int, ts: datetime) -> None:
        """Track the pool toward `target`, in place. A shrinking zone drops a
        random subset of its existing phones — this module has no upstream
        signal for *which* real device left, only that the count fell — and a
        growing zone gains new phones, due to report immediately, since they
        have not reported in this zone before."""
        if len(pool) > target:
            drop = len(pool) - target
            drop_idx = set(self._rng.choice(len(pool), size=drop, replace=False).tolist())
            for i in sorted(drop_idx, reverse=True):
                del pool[i]
        while len(pool) < target:
            pool.append(
                _Phone(
                    ephemeral_id=uuid4().hex,
                    rotate_at=ts + timedelta(minutes=self.id_rotation_minutes),
                    next_report_at=ts,
                )
            )

    def _assign_motion_states(self, n: int, motion_mix: dict[str, float]) -> list[MotionState]:
        by_state = _split_evenly(n, motion_mix)
        states = [state for state, count in by_state.items() for _ in range(count)]
        order = self._rng.permutation(len(states))
        return [states[i] for i in order]  # type: ignore[return-value]
