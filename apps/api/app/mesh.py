"""
Lane A adapter — turns the raw phone-mesh report stream into privacy-gated
`Observation`s (PRD §5.2, §5.5).

    raw MeshReports  --[privacy.dedupe]-->  --[privacy.kanon_gate]-->
        (zone below k: publishes nothing)
        (zone at/above k: privacy.dp_noise on the count)  -->  one Observation

This is the only place in the codebase a phone's `ephemeral_id` is read for
anything other than schema validation. `aggregate_zone` consumes it to count
distinct reporters and never puts it on the `Observation` that comes out —
grep the return value; it is not there.

**Why `count` and `density` are extrapolated, not raw.** A raw reporter tally
answers "how many phones did we hear from", which understates true occupancy
by the mesh's adoption rate. `mesh.penetration` (a config constant — PRD calls
it "estimated mesh penetration") is the assumed sampling fraction, so
`extrapolated = dp_count / penetration` is the standard survey-expansion
estimate of the true headcount, and `coverage = penetration` is what fusion
(PRD §5.6) uses to *discount* that estimate — a low-penetration zone's
extrapolation is noisier, and fusion already knows to trust it less. Density
follows directly: `extrapolated / area_m2`.

**Why velocity and divergence are never set.** A phone resolves its zone from
~100 m GPS and reports a coarse speed_bucket, not a position precise enough to
derive a 2-D velocity vector or a spatial gradient. Mesh's honest dynamics
contribution is scalar: `speed_var`, taken as the *variance of reporters'
speed_bucket-mapped scalar speeds this window* — real population speed
heterogeneity, and a third, independently-derived estimate of the same
turbulence quantity vision gets from spatial flow variance and the simulator
gets from its population mixture (see docs/RISK_MODEL.md, "Fusion").
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Optional

import numpy as np

from app.config import MeshConfig
from app.privacy import dedupe, dp_noise, kanon_gate, purge_stale
from app.schemas import MeshReport, Observation

SOURCE_ID = "mesh"


@dataclass(frozen=True)
class PrivacyStatus:
    """PRD §11.3 `GET /v1/privacy/status` — live evidence that the gate is
    doing something, not a claim about it."""

    k_anonymity: int
    dp_epsilon: float
    suppressed_zones: list[str]
    reporting_zones: list[str]
    distinct_reporters: int


def _population_variance(values: list[float]) -> float:
    if len(values) < 2:
        return 0.0
    mean = sum(values) / len(values)
    return sum((v - mean) ** 2 for v in values) / len(values)


def aggregate_zone(
    zone_id: str,
    reports: list[MeshReport],
    area_m2: float,
    cfg: MeshConfig,
    k: int,
    epsilon: float,
    rng: Optional[np.random.Generator] = None,
    ts: Optional[datetime] = None,
) -> Optional[Observation]:
    """One zone's window of raw reports -> one mesh Observation, or None if
    the k-anonymity gate suppresses it. `reports` should already be windowed
    to this zone; dedupe runs here regardless, so a caller that forgot is
    still safe."""
    reporters = dedupe(reports)
    if not kanon_gate(reporters, k):
        return None

    dp_count = max(0.0, dp_noise(len(reporters), epsilon, rng))
    extrapolated = dp_count / cfg.penetration

    motion_totals: dict[str, int] = defaultdict(int)
    speeds: list[float] = []
    for r in reporters:
        motion_totals[r.motion_state] += 1
        speeds.append(getattr(cfg.speed_bucket_ms, r.speed_bucket))
    motion_mix = {state: n / len(reporters) for state, n in motion_totals.items()}

    return Observation(
        zone_id=zone_id,
        source_id=SOURCE_ID,
        modality="mesh",
        ts=ts or datetime.now(timezone.utc),
        count=round(extrapolated),
        density=extrapolated / area_m2,
        speed_var=_population_variance(speeds),
        motion_mix=motion_mix,
        coverage=cfg.penetration,
        confidence=cfg.confidence,
    )


@dataclass
class MeshAdapter:
    """Owns the raw-report buffer across ticks. Reports arrive on their own
    12 s cadence (PRD §5.2), decoupled from the 2 s simulation tick, so they
    have to be pooled across several ticks before there is anything to
    aggregate — this class is the pool. `reset()` (called alongside every
    other pipeline component on a simulator seek/reset) drops it, so a replay
    starts from an empty mesh exactly like a live deployment would."""

    cfg: MeshConfig
    k_anonymity: int
    dp_epsilon: float
    _pending: dict[str, list[MeshReport]] = field(default_factory=lambda: defaultdict(list))
    _last_status: Optional[PrivacyStatus] = None

    def reset(self) -> None:
        self._pending.clear()
        self._last_status = None

    def ingest(self, reports: list[MeshReport]) -> None:
        """The one door every phone report arrives through — analogous to
        Store.ingest_observations, but pre-privacy-gate."""
        for r in reports:
            self._pending[r.zone_id].append(r)

    def aggregate(
        self, zone_ids: list[str], ts: datetime, area_by_zone: dict[str, float], rng: Optional[np.random.Generator] = None
    ) -> list[Observation]:
        """Age out anything past the aggregation window, publish one
        Observation per zone that clears k-anonymity, and report what
        happened via `last_status`."""
        cutoff_age = self.cfg.aggregation_window_seconds
        observations: list[Observation] = []
        suppressed: list[str] = []
        reporting: list[str] = []
        total_reporters = 0

        for zone_id in zone_ids:
            fresh = purge_stale(self._pending.get(zone_id, []), ts, cutoff_age)
            self._pending[zone_id] = fresh
            if not fresh:
                continue
            obs = aggregate_zone(zone_id, fresh, area_by_zone[zone_id], self.cfg, self.k_anonymity, self.dp_epsilon, rng, ts)
            if obs is None:
                suppressed.append(zone_id)
            else:
                observations.append(obs)
                reporting.append(zone_id)
                total_reporters += len(dedupe(fresh))

        self._last_status = PrivacyStatus(
            k_anonymity=self.k_anonymity,
            dp_epsilon=self.dp_epsilon,
            suppressed_zones=sorted(suppressed),
            reporting_zones=sorted(reporting),
            distinct_reporters=total_reporters,
        )
        return observations

    @property
    def status(self) -> PrivacyStatus:
        return self._last_status or PrivacyStatus(
            k_anonymity=self.k_anonymity, dp_epsilon=self.dp_epsilon, suppressed_zones=[], reporting_zones=[], distinct_reporters=0
        )
