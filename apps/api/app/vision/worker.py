"""
Vision worker — one camera's frame loop, turned into Observations (PRD §5.3).

Per frame pair, per zone the camera covers, this emits **two** Observations
rather than one:

    count Observation:  count, density              confidence = saturation-adjusted
    flow  Observation:  velocity, speed_var, divergence   confidence = cfg.vision.flow_confidence

This is how "above a per-camera calibrated saturation point, the adapter
lowers its self-reported confidence on count while keeping confidence on the
flow fields high" (PRD §5.3) is implemented without a schema change:
`Observation.confidence` is one scalar for the whole observation, so two
observations sharing a source_id and modality — fusion already handles this,
weighting each field independently — is the mechanism, not a workaround. Both
carry the same `source_id`, so `sources` (and therefore corroboration
counting) still see this as *one* camera, not two.

Frame-to-frame state (the previous grayscale frame, needed for optical flow)
lives on the worker instance — call `process_frame` once per new frame, in
order; there is nothing to diff against on the very first call, so it returns
no Observations that time.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import numpy as np

from app.config import VisionConfig
from app.schemas import Observation
from app.twin import Twin
from app.vision.detect import Detector
from app.vision.flow import FlowEngine
from app.vision.homography import Homography


@dataclass
class VisionWorker:
    homography: Homography
    flow_engine: FlowEngine
    detector: Detector
    twin: Twin
    cfg: VisionConfig
    _zone_masks: dict[str, np.ndarray] = field(init=False, repr=False)
    _prev_gray: Optional[np.ndarray] = field(default=None, init=False, repr=False)
    _prev_ts: Optional[datetime] = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        self._zone_masks = {
            zone_id: self.homography.zone_mask(
                [self.twin.to_local_m(lon, lat) for lon, lat in self.twin.zone(zone_id).polygon[:-1]]
            )
            for zone_id in self.homography.calibration.zone_ids
        }

    @property
    def camera_id(self) -> str:
        return self.homography.calibration.camera_id

    def reset(self) -> None:
        """Drop frame-to-frame state — called alongside every other pipeline
        component on a simulator seek/reset, so a replay never diffs a frame
        against one from before the discontinuity."""
        self._prev_gray = None
        self._prev_ts = None

    def process_frame(self, frame_gray: np.ndarray, ts: datetime) -> list[Observation]:
        """One new frame. Returns [] on the first call after construction or
        `reset()` — there is no previous frame to compute flow against yet."""
        detections = self.detector.detect(frame_gray)
        counts = self._counts_by_zone(detections, frame_gray.shape)

        observations: list[Observation] = []
        if self._prev_gray is not None and self._prev_ts is not None:
            dt = (ts - self._prev_ts).total_seconds()
            if dt > 0:
                flow_px = self.flow_engine.compute_flow_px(self._prev_gray, frame_gray)
                velocity_m = self.flow_engine.velocity_field_m(flow_px, dt)
                divergence = self.flow_engine.divergence_field(velocity_m)
                for zone_id, mask in self._zone_masks.items():
                    observations.extend(self._zone_observations(zone_id, counts[zone_id], velocity_m, divergence, mask, ts))

        self._prev_gray = frame_gray
        self._prev_ts = ts
        return observations

    def _counts_by_zone(self, detections, frame_shape: tuple[int, int]) -> dict[str, int]:
        h, w = frame_shape[:2]
        counts = {zone_id: 0 for zone_id in self._zone_masks}
        for d in detections:
            x, y = int(round(d.px)), int(round(d.py))
            if not (0 <= x < w and 0 <= y < h):
                continue  # a detection whose centroid falls outside the frame is not attributable to any zone
            for zone_id, mask in self._zone_masks.items():
                if mask[y, x]:
                    counts[zone_id] += 1
        return counts

    def _zone_observations(self, zone_id, count, velocity_m, divergence, mask, ts) -> list[Observation]:
        area = self.twin.zone(zone_id).area_m2
        density = count / area
        stats = self.flow_engine.zone_stats(velocity_m, divergence, mask)

        common = dict(zone_id=zone_id, source_id=self.camera_id, modality="vision", ts=ts, coverage=1.0)
        return [
            Observation(**common, count=count, density=density, confidence=self._count_confidence(density)),
            Observation(
                **common,
                velocity=stats.velocity,
                speed_var=stats.speed_var,
                divergence=stats.divergence,
                confidence=self.cfg.flow_confidence,
            ),
        ]

    def _count_confidence(self, density: float) -> float:
        """PRD §5.3: full confidence up to the calibrated saturation point,
        then a ramp down to a floor by 2x saturation density — a smooth
        version of "lowers its self-reported confidence", not a discontinuous
        step, since detector error grows gradually with overlap rather than
        snapping at one threshold."""
        sat = self.cfg.saturation_density_pm2
        if density <= sat:
            return 1.0
        floor = self.cfg.count_confidence_floor
        t = min(1.0, (density - sat) / sat)
        return 1.0 - t * (1.0 - floor)
