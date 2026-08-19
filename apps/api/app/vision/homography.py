"""
Homography — image pixels <-> venue metres, calibrated once per camera
(PRD §5.3).

A single 3x3 projective transform recovered from four point correspondences
(`cv2.findHomography`) is enough because the ground a crowd stands on is
locally planar — the same assumption every "virtual line" or "bird's-eye"
CCTV analytics tool relies on. It buys two things `flow.py` and `detect.py`
both need: speeds in real m/s instead of px/frame (so they compare directly
to `WALKING_SPEED_MS` and the risk model's thresholds), and person counts
attributable to a specific zone polygon instead of a screen rectangle.

The world frame here is the twin's own local ENU metres (`Twin.to_local_m`) —
not a second, camera-private coordinate system — so a zone's polygon (already
known in that frame) projects straight into image space with no extra
calibration step, and the vision worker never needs to reconcile two
different "world".
"""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
from pydantic import BaseModel, ConfigDict, Field


class CameraCalibration(BaseModel):
    """One camera's 4-point calibration file (`data/calib/*.homography.json`).
    `world_points_m` are in the twin's local ENU frame — see module docstring."""

    model_config = ConfigDict(extra="ignore")  # calibration files may carry a human "_comment"

    camera_id: str
    zone_ids: list[str]
    frame_width: int = Field(gt=0)
    frame_height: int = Field(gt=0)
    image_points: list[tuple[float, float]] = Field(min_length=4, max_length=4)
    world_points_m: list[tuple[float, float]] = Field(min_length=4, max_length=4)

    @classmethod
    def load(cls, path: str | Path) -> "CameraCalibration":
        return cls(**json.loads(Path(path).read_text()))


class Homography:
    """Wraps the calibrated image<->world transform for one camera."""

    def __init__(self, calibration: CameraCalibration):
        self.calibration = calibration
        image = np.array(calibration.image_points, dtype=np.float64)
        world = np.array(calibration.world_points_m, dtype=np.float64)
        h, _mask = cv2.findHomography(image, world, method=0)  # exact DLT — 4 points, no outliers to reject
        if h is None:
            raise ValueError(f"findHomography failed for camera '{calibration.camera_id}' — check calibration points")
        self.to_world_matrix = h
        self.to_image_matrix = np.linalg.inv(h)

    @classmethod
    def load(cls, path: str | Path) -> "Homography":
        return cls(CameraCalibration.load(path))

    def to_world(self, points_px: np.ndarray) -> np.ndarray:
        """(N, 2) image pixel coords -> (N, 2) world metre coords."""
        return _apply(points_px, self.to_world_matrix)

    def to_image(self, points_m: np.ndarray) -> np.ndarray:
        """(N, 2) world metre coords -> (N, 2) image pixel coords."""
        return _apply(points_m, self.to_image_matrix)

    def local_area_scale_m2_per_px2(self, point_m: tuple[float, float]) -> float:
        """|det(Jacobian)| of image->world at the image location of this world
        point: how many world m^2 one image px^2 represents there. This is
        what turns a physical footprint estimate ("a standing person occupies
        about 0.25 m^2") into a detector's expected silhouette size in *this
        camera's* pixels at *this* position — necessarily position-dependent
        under a projective map, so callers evaluate it at whatever point
        they need the local scale (typically a zone's centroid)."""
        eps = 1.0
        px = self.to_image(np.array([point_m]))[0]
        base = self.to_world(np.array([px]))[0]
        step_x = self.to_world(np.array([px + [eps, 0.0]]))[0]
        step_y = self.to_world(np.array([px + [0.0, eps]]))[0]
        jacobian = np.array([[step_x[0] - base[0], step_y[0] - base[0]], [step_x[1] - base[1], step_y[1] - base[1]]])
        return abs(float(np.linalg.det(jacobian)))

    def zone_mask(self, zone_polygon_m: list[tuple[float, float]]) -> np.ndarray:
        """A zone's world-metre polygon, rasterised into this camera's image
        plane as a boolean mask — the region `detect.py` and `flow.py`
        restrict their per-zone aggregation to. Computed from the twin's own
        zone geometry, not authored per camera, so adding a zone to a
        camera's coverage is a one-line calibration-file edit, not new
        per-camera geometry work."""
        world = np.array(zone_polygon_m, dtype=np.float64)
        image_pts = self.to_image(world)
        mask = np.zeros((self.calibration.frame_height, self.calibration.frame_width), dtype=np.uint8)
        cv2.fillPoly(mask, [np.round(image_pts).astype(np.int32)], color=1)
        return mask.astype(bool)


def _apply(points: np.ndarray, matrix: np.ndarray) -> np.ndarray:
    points = np.asarray(points, dtype=np.float64).reshape(-1, 1, 2)
    transformed = cv2.perspectiveTransform(points, matrix)
    return transformed.reshape(-1, 2)
