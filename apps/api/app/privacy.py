"""
Privacy gate — every raw sensing input passes through this module before
anything else touches it (PRD §5.5).

Three controls live here, applied in this order to the raw phone-mesh report
stream (the only lane with a pre-aggregation, per-individual signal — vision
and the simulator never produce anything finer than a zone-level number, so
they have nothing for this gate to act on):

1. **Dedupe by ephemeral ID.** A phone that reports twice inside one
   aggregation window (retry, reconnect, clock skew) must count once. The ID
   is used for exactly this and nothing else — see `Observation.ephemeral_id`'s
   docstring in `app/schemas.py`. It never reaches a log, a database row, or a
   response body; `dedupe` and everything downstream of it consumes the ID
   and returns reports that no longer carry it as a distinguishing feature.
2. **k-anonymity suppression.** A zone with fewer than `k` distinct reporters
   this window publishes no mesh-derived figure at all, for either count or
   the motion distribution. Below k, an individual report is a meaningful
   fraction of the total — "3 of 4 phones in this queue are jostling" says
   something about specific people in a way "340 of 1200" does not.
3. **Differential privacy.** The (already k-anonymised) reporter count gets
   Laplace noise before publication: `n' = n + Lap(scale=Δf/ε)`, Δf=1. With
   ε=1.0 the noise has σ = sqrt(2)/ε ≈ 1.41 persons — negligible against the
   hundreds or thousands a zone actually holds, while giving a formal
   guarantee that no individual report changes what gets published by more
   than the mechanism already allows for.

Coordinate stripping is the fourth control PRD §5.5 lists, and it needs no
code here: `MeshReport` and `Observation` are `extra="forbid"` Pydantic models
with no lat/lng field, so the schema itself is the enforcement — a payload
carrying coordinates is rejected by FastAPI before this module, or any other,
ever sees it. See `tests/test_privacy.py` for the check that proves it.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional, Sequence

import numpy as np

from app.schemas import MeshReport


def dedupe(reports: Sequence[MeshReport]) -> list[MeshReport]:
    """One report per ephemeral ID per zone — the latest one. A phone that
    resends (retry, reconnect) must not inflate the reporter count or double
    up in the motion-mix tally."""
    latest: dict[tuple[str, str], MeshReport] = {}
    for report in reports:
        key = (report.zone_id, report.ephemeral_id)
        current = latest.get(key)
        if current is None or report.ts >= current.ts:
            latest[key] = report
    return list(latest.values())


def purge_stale(reports: Sequence[MeshReport], now: datetime, max_age_seconds: float) -> list[MeshReport]:
    """Drop reports older than `max_age_seconds`. This is the retention
    mechanism `config.yaml`'s `privacy.retention.raw_hours` names — in this
    system a raw report's actual lifetime is far shorter than that ceiling
    (it is aggregated and discarded within one `mesh.aggregation_window_seconds`
    window, well under a minute of wall-clock processing), so this function is
    exercised at the aggregation-window boundary, not at the 24-hour one. It
    is real and tested so the retention *mechanism* is not aspirational — a
    persistent raw store, were one ever added, would call this and inherit a
    correctly-behaving purge rather than needing one written from scratch."""
    cutoff = now - timedelta(seconds=max_age_seconds)
    return [r for r in reports if r.ts >= cutoff]


def kanon_gate(reports: Sequence[MeshReport], k: int) -> bool:
    """PRD §5.5: publish a mesh figure for this zone only if at least `k`
    distinct reporters are behind it. Call after `dedupe` — this counts
    reports, and dedupe is what makes one report equal one person."""
    return len({r.ephemeral_id for r in reports}) >= k


def dp_noise(true_count: int, epsilon: float, rng: Optional[np.random.Generator] = None) -> float:
    """Laplace mechanism, sensitivity 1: `n' = n + Lap(scale=1/epsilon)`.

    Returns a float — the caller decides how to round and whether to clamp at
    zero, since that is a modelling choice that does not belong in the privacy
    primitive itself. `rng` is injectable (a `numpy.random.Generator`) so
    tests can seed it and assert the exact draw rather than only its
    distribution, and so the demo's own RNG is not perturbed by a real
    (non-seeded) generator being created here on every call."""
    generator = rng or np.random.default_rng()
    return true_count + float(generator.laplace(loc=0.0, scale=1.0 / epsilon))
