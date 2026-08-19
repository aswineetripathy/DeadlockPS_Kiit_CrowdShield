"""
Multi-modal fusion — combine every fresh Observation for a zone into one
authoritative ZoneState (PRD §5.6).

    w(obs) = confidence x coverage x staleness_decay(age)
             staleness_decay = exp(-age_seconds / tau)

    density_fused    = sum(w * density) / sum(w)
    velocity_fused    = sum(w * velocity) / sum(w)      (vector mean)
    speed_var_fused   = sum(w * speed_var) / sum(w)
    divergence_fused  = sum(w * divergence) / sum(w)

    zone_confidence   = 1 - prod(1 - confidence_i)      # independent-source combination
    modalities_agree  = |rho_mesh - rho_vision| / max(rho) < tolerance

Two things this formula does not spell out, both handled the same way:

**Missing fields.** "Any subset may be present; fusion handles missing
fields" (PRD §5.1) means the weighted average for each field runs only over
the observations that actually reported it, using each observation's own
weight — an Observation silent on `divergence` neither contributes 0 to that
average nor drags its weight down for the fields it did report.

**The two fields PRD §6.1 added that §5.6's formula predates** — `counterflow`
(kappa) and `throughflow` (Q), see `Observation`'s docstring — are fused by
the identical weighted-average rule as density/velocity/speed_var/divergence.
`jostle_fraction` is not its own Observation field; it is read off the fused
`motion_mix` (itself weighted-averaged per key), which is how PRD §6.1
already defines it ("J | Jostle fraction | mesh motion_mix['jostling']").
"""

from __future__ import annotations

import math
from datetime import datetime

from app.config import FusionConfig
from app.schemas import Observation, ZoneState

_VECTOR_FIELDS = ("density", "speed_var", "divergence", "counterflow", "throughflow")


def _weight(obs: Observation, ts: datetime, tau: float) -> float:
    age_seconds = max(0.0, (ts - obs.ts).total_seconds())
    return obs.confidence * obs.coverage * math.exp(-age_seconds / tau)


def _weighted_scalar(obs_list: list[Observation], weights: list[float], field: str) -> tuple[float, float]:
    """Weighted mean of one optional scalar field over the observations that
    reported it. Returns (value, total_weight_used) — total_weight_used is 0
    when nothing reported the field, which the caller uses to leave that
    field at its default rather than publish a fused value from zero inputs."""
    num = den = 0.0
    for obs, w in zip(obs_list, weights):
        value = getattr(obs, field)
        if value is None:
            continue
        num += w * value
        den += w
    return (num / den, den) if den > 0 else (0.0, 0.0)


def _weighted_velocity(obs_list: list[Observation], weights: list[float]) -> tuple[tuple[float, float], float]:
    num_x = num_y = den = 0.0
    for obs, w in zip(obs_list, weights):
        if obs.velocity is None:
            continue
        num_x += w * obs.velocity[0]
        num_y += w * obs.velocity[1]
        den += w
    return ((num_x / den, num_y / den), den) if den > 0 else ((0.0, 0.0), 0.0)


def _weighted_motion_mix(obs_list: list[Observation], weights: list[float]) -> dict[str, float]:
    """Weighted average of each motion_mix key across sources that reported
    it, then renormalised to sum to 1 — mixing two already-normalised
    distributions with mismatched weight totals does not itself sum to 1."""
    sums: dict[str, float] = {}
    weight_totals: dict[str, float] = {}
    for obs, w in zip(obs_list, weights):
        if obs.motion_mix is None:
            continue
        for key, value in obs.motion_mix.items():
            sums[key] = sums.get(key, 0.0) + w * value
            weight_totals[key] = weight_totals.get(key, 0.0) + w
    fused = {k: sums[k] / weight_totals[k] for k in sums if weight_totals[k] > 0}
    total = sum(fused.values())
    return {k: v / total for k, v in fused.items()} if total > 0 else {}


def fuse_zone(zone_id: str, obs_list: list[Observation], ts: datetime, cfg: FusionConfig) -> ZoneState:
    """One zone's fresh Observations -> one ZoneState, per PRD §5.6."""
    weights = [_weight(o, ts, cfg.staleness_tau_seconds) for o in obs_list]

    density, _ = _weighted_scalar(obs_list, weights, "density")
    speed_var, _ = _weighted_scalar(obs_list, weights, "speed_var")
    divergence, _ = _weighted_scalar(obs_list, weights, "divergence")
    counterflow, _ = _weighted_scalar(obs_list, weights, "counterflow")
    throughflow, _ = _weighted_scalar(obs_list, weights, "throughflow")
    velocity, _ = _weighted_velocity(obs_list, weights)
    motion_mix = _weighted_motion_mix(obs_list, weights)

    occupancy = next((o.count for o in obs_list if o.count is not None), None)

    zone_confidence = 1.0
    for obs in obs_list:
        zone_confidence *= 1.0 - obs.confidence
    zone_confidence = 1.0 - zone_confidence

    modalities_agree = _modalities_agree(obs_list, cfg.modalities_agree_tolerance)

    return ZoneState(
        zone_id=zone_id,
        ts=ts,
        density=density,
        velocity=velocity,
        speed_var=speed_var,
        divergence=divergence,
        counterflow_ratio=counterflow,
        jostle_fraction=motion_mix.get("jostling", 0.0),
        throughflow=throughflow,
        occupancy=occupancy or 0,
        confidence=zone_confidence,
        modalities_agree=modalities_agree,
        sources=sorted({o.source_id for o in obs_list}),
    )


def _modalities_agree(obs_list: list[Observation], tolerance: float) -> bool:
    """PRD §5.6: |rho_mesh - rho_vision| / max(rho) < tolerance. Only
    meaningful when both a mesh-derived and a vision-derived density are on
    the table this tick — with fewer than two independent readings there is
    nothing to agree or disagree, so this is False by construction, which is
    exactly what the corroboration gate (app/alerting.py) needs: it already
    requires >=2 distinct sources on top of this flag, so a single-modality
    tick can never look "agreed" merely by having no contradiction."""
    mesh_densities = [o.density for o in obs_list if o.modality == "mesh" and o.density is not None]
    vision_densities = [o.density for o in obs_list if o.modality == "vision" and o.density is not None]
    if not mesh_densities or not vision_densities:
        return False
    rho_mesh = sum(mesh_densities) / len(mesh_densities)
    rho_vision = sum(vision_densities) / len(vision_densities)
    denom = max(rho_mesh, rho_vision)
    if denom <= 0:
        return True  # both report zero — trivially in agreement
    return abs(rho_mesh - rho_vision) / denom < tolerance
