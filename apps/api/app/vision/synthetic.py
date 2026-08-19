"""
Synthetic camera source — Lane B driven by the simulator's own crowd, for
demo and replay when there is no real camera feed (the vision-side twin of
`app/sim/mesh_swarm.py`; read that module's docstring first for the shared
"honest, not circular" argument).

Each rendered frame carries `round(true_occupancy)` person-blobs — full
occupancy, not a sampled fraction, because a camera (unlike a phone that
needs to be carried and consented to) sees everyone in its field of view.
This is the precise place vision and mesh differ, and it is why this module
has no `penetration` parameter where `mesh_swarm.py` has one.

Dot positions persist and drift across calls rather than being re-rolled
each frame: optical flow has nothing to measure between two frames of
independently-random noise, exactly as a real camera would have nothing to
track between two unrelated images. Each dot's world-space position advances
by the CTM's own velocity for that zone this tick, plus Gaussian jitter scaled
by `sqrt(zt.speed_var)` — the CTM's own turbulence estimate, made literal as
per-person positional noise so that Farnebäck, measuring the *rendered
consequence* of that noise, arrives at its own independent turbulence
estimate rather than having one handed to it.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

import cv2
import numpy as np

from app.sim.engine import ZoneTick
from app.twin import Twin
from app.vision.homography import Homography

MAX_RENDERED_PERSONS = 1200  # performance cap — see module docstring's perf note below


@dataclass
class SyntheticCameraSource:
    """Renders one camera's frames from CTM ground truth for a single zone.
    `person_radius_px` should be sized from the homography's local scale
    (`worker.py`'s helper does this) so the rendered blobs are consistent
    with the same camera's own detector calibration."""

    homography: Homography
    twin: Twin
    zone_id: str
    person_radius_px: float
    rng: np.random.Generator = field(default_factory=np.random.default_rng)
    _positions_world: Optional[np.ndarray] = field(default=None, init=False, repr=False)

    def __post_init__(self) -> None:
        h, w = self.homography.calibration.frame_height, self.homography.calibration.frame_width
        self._mask = self.homography.zone_mask(
            [self.twin.to_local_m(lon, lat) for lon, lat in self.twin.zone(self.zone_id).polygon[:-1]]
        )
        self._frame_shape = (h, w)
        ys, xs = np.where(self._mask)
        self._mask_pixels = np.stack([xs, ys], axis=1).astype(np.float64)

    def reset(self) -> None:
        self._positions_world = None

    def render(self, zt: ZoneTick, dt_seconds: float) -> np.ndarray:
        """One frame reflecting this tick's CTM state. Population is capped
        at `MAX_RENDERED_PERSONS`: past that point additional real people
        would render as an even more heavily overlapping mass that a
        `BlobDetector` already reads as fewer distinguishable blobs than
        exist (the saturation behaviour PRD §5.3 describes), so capping the
        *drawing* cost at a point well past where the detector has already
        saturated changes rendering speed, not the reported density."""
        target_n = min(round(zt.occupancy_inbound + zt.occupancy_outbound), MAX_RENDERED_PERSONS)
        self._positions_world = self._advance(target_n, zt, dt_seconds)

        frame = np.zeros(self._frame_shape, dtype=np.uint8)
        if len(self._positions_world) > 0:
            pixel_positions = self.homography.to_image(self._positions_world)
            radius = round(self.person_radius_px)
            for x, y in pixel_positions:
                cv2.circle(frame, (int(round(x)), int(round(y))), radius, color=255, thickness=-1)
        return frame

    def _advance(self, target_n: int, zt: ZoneTick, dt_seconds: float) -> np.ndarray:
        if target_n <= 0:
            return np.empty((0, 2))

        jitter_scale = (max(0.0, zt.speed_var) ** 0.5) * dt_seconds
        if self._positions_world is not None and len(self._positions_world) > 0:
            drift = np.array(zt.velocity) * dt_seconds
            jitter = self.rng.normal(scale=jitter_scale, size=self._positions_world.shape) if jitter_scale > 0 else 0.0
            moved = self._positions_world + drift + jitter
            inside = self._world_points_in_mask(moved)
            survivors = moved[inside]
        else:
            survivors = np.empty((0, 2))

        if len(survivors) > target_n:
            keep = self.rng.choice(len(survivors), size=target_n, replace=False)
            return survivors[keep]

        n_new = target_n - len(survivors)
        new_positions = self._sample_mask_positions(n_new)
        return np.vstack([survivors, new_positions]) if len(survivors) else new_positions

    def _sample_mask_positions(self, n: int) -> np.ndarray:
        if n <= 0:
            return np.empty((0, 2))
        idx = self.rng.integers(0, len(self._mask_pixels), size=n)
        pixel_positions = self._mask_pixels[idx]
        return self.homography.to_world(pixel_positions)

    def _world_points_in_mask(self, world_points: np.ndarray) -> np.ndarray:
        pixel_points = self.homography.to_image(world_points)
        h, w = self._frame_shape
        xs = np.round(pixel_points[:, 0]).astype(int)
        ys = np.round(pixel_points[:, 1]).astype(int)
        in_bounds = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
        result = np.zeros(len(world_points), dtype=bool)
        if in_bounds.any():
            result[in_bounds] = self._mask[ys[in_bounds], xs[in_bounds]]
        return result
