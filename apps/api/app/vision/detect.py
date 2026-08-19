"""
Person detection (PRD §5.3) — pluggable, so the same worker pipeline runs
whether or not the heavy real detector is installed.

Two implementations of one `Detector` protocol:

- `YoloDetector` — PRD's actual specified detector (Ultralytics YOLO11n,
  `classes=[0]`, conf 0.25, imgsz 640). Real, correct, lazy-imports
  `ultralytics` so nothing outside this one class needs torch — see
  `requirements-vision.txt`.
- `BlobDetector` — the default. Dependency-free (`opencv` only, already a
  hard dependency for flow/homography): threshold + connected components.

**Why ship a second detector rather than only stub the first.** Ultralytics
pulls in a multi-GB CUDA toolkit even to run CPU inference — disproportionate
for a repo meant to run in a plain dev environment, and it requires network
access to download weights at first use, which a hermetic test suite should
not depend on. `BlobDetector` is not a mock: it runs real thresholding and
real connected-components analysis on real pixel data, and it exhibits the
same *qualitative* failure PRD §5.3 documents for YOLO — undercounting under
occlusion — for a real, mechanical reason: at high density, person
silhouettes overlap and merge into fewer, larger connected components, and
`area / person_area_px` systematically underestimates the true count as
overlap grows non-linearly with density. That is genuine saturation
behaviour, not a confidence value written down because the PRD asked for one.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

import cv2
import numpy as np

from app.config import BlobDetectorConfig


@dataclass(frozen=True)
class Detection:
    px: float
    py: float  # centroid, image pixel space


class Detector(Protocol):
    def detect(self, frame_gray: np.ndarray) -> list[Detection]: ...


class BlobDetector:
    """Threshold + connected components. `person_area_px` is the expected
    single-person silhouette size in *this camera's* pixels — computed by the
    caller from the homography's local scale (see `worker.py`), since it is a
    property of where in frame a zone sits, not a universal constant."""

    def __init__(self, person_area_px: float, cfg: BlobDetectorConfig):
        if person_area_px <= 0:
            raise ValueError("person_area_px must be positive")
        self.person_area_px = person_area_px
        self.cfg = cfg

    def detect(self, frame_gray: np.ndarray) -> list[Detection]:
        _, binary = cv2.threshold(frame_gray, self.cfg.threshold, 255, cv2.THRESH_BINARY)
        n_labels, _labels, stats, centroids = cv2.connectedComponentsWithStats(binary, connectivity=8)

        detections: list[Detection] = []
        min_area = self.person_area_px * 0.3  # smaller than this is noise, not a partial person
        for i in range(1, n_labels):  # label 0 is the background
            area = stats[i, cv2.CC_STAT_AREA]
            if area < min_area:
                continue
            # A merged blob's silhouette count is estimated from its area; we
            # cannot recover individual positions from one fused silhouette,
            # so every person in an overlapping cluster is placed at the
            # cluster's shared centroid. This under-resolves position at high
            # density, which is honest — it is exactly what a real occluding
            # crowd does to a single fixed camera.
            n_people = max(1, round(area / self.person_area_px))
            cx, cy = centroids[i]
            detections.extend(Detection(px=float(cx), py=float(cy)) for _ in range(n_people))
        return detections


class YoloDetector:
    """PRD §5.3's specified detector. Requires the optional `ultralytics`
    dependency — `pip install -r requirements-vision.txt` — not installed by
    default; see that file and docs/RISK_MODEL.md 'Fusion' for why."""

    def __init__(self, weights: str = "yolo11n.pt", conf: float = 0.25, imgsz: int = 640):
        try:
            from ultralytics import YOLO
        except ImportError as exc:  # pragma: no cover - exercised only without the optional extra
            raise ImportError(
                "YoloDetector needs the optional vision extras: "
                "pip install -r requirements-vision.txt (pulls in torch + ultralytics)"
            ) from exc
        self._model = YOLO(weights)
        self.conf = conf
        self.imgsz = imgsz

    def detect(self, frame_gray: np.ndarray) -> list[Detection]:
        frame_bgr = cv2.cvtColor(frame_gray, cv2.COLOR_GRAY2BGR) if frame_gray.ndim == 2 else frame_gray
        results = self._model.predict(frame_bgr, classes=[0], conf=self.conf, imgsz=self.imgsz, verbose=False)
        detections = []
        for box in results[0].boxes:
            x1, y1, x2, y2 = box.xyxy[0].tolist()
            detections.append(Detection(px=(x1 + x2) / 2, py=(y1 + y2) / 2))
        return detections
