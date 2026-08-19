"""Person detection: the pluggable Detector protocol (PRD §5.3)."""

import numpy as np
import pytest

from app.config import get_config
from app.vision.detect import BlobDetector, Detection, YoloDetector

CFG = get_config().vision.blob_detector
PERSON_AREA_PX = 120.0  # a representative single-person silhouette size for these tests


def blank_frame(size=200) -> np.ndarray:
    return np.zeros((size, size), dtype=np.uint8)


def draw_person(frame: np.ndarray, cx: int, cy: int, radius: int = 6) -> None:
    import cv2

    cv2.circle(frame, (cx, cy), radius, color=255, thickness=-1)


def test_rejects_a_non_positive_person_area():
    with pytest.raises(ValueError):
        BlobDetector(person_area_px=0, cfg=CFG)


def test_an_empty_frame_detects_nobody():
    detector = BlobDetector(person_area_px=PERSON_AREA_PX, cfg=CFG)
    assert detector.detect(blank_frame()) == []


def test_a_single_isolated_blob_is_one_detection():
    frame = blank_frame()
    draw_person(frame, 100, 100, radius=6)  # area ~= pi*36 ~= 113, close to PERSON_AREA_PX
    detections = BlobDetector(person_area_px=PERSON_AREA_PX, cfg=CFG).detect(frame)
    assert len(detections) == 1
    assert detections[0].px == pytest.approx(100, abs=2)
    assert detections[0].py == pytest.approx(100, abs=2)


def test_well_separated_blobs_are_counted_exactly():
    frame = blank_frame(size=300)
    positions = [(30, 30), (100, 30), (170, 30), (30, 100), (100, 100), (170, 100)]
    for cx, cy in positions:
        draw_person(frame, cx, cy, radius=6)
    detections = BlobDetector(person_area_px=PERSON_AREA_PX, cfg=CFG).detect(frame)
    assert len(detections) == len(positions)


def test_sub_threshold_noise_is_not_a_detection():
    frame = blank_frame()
    import cv2

    cv2.circle(frame, (50, 50), 1, color=255, thickness=-1)  # a couple of pixels, not a person
    detections = BlobDetector(person_area_px=PERSON_AREA_PX, cfg=CFG).detect(frame)
    assert detections == []


def test_overlapping_blobs_merge_and_undercount():
    """The real, mechanical saturation behaviour PRD §5.3 describes: as
    people (blobs) pack together, their silhouettes fuse into one connected
    component, and area-based estimation increasingly undercounts the true
    number as overlap grows. This is not asserted by fiat -- it's produced by
    real connected-components analysis on real overlapping circles."""
    detector = BlobDetector(person_area_px=PERSON_AREA_PX, cfg=CFG)

    separated = blank_frame(size=300)
    for i in range(8):
        draw_person(separated, 30 + i * 35, 100, radius=6)
    separated_count = len(detector.detect(separated))

    packed = blank_frame(size=300)
    for i in range(8):
        draw_person(packed, 100 + i * 5, 100, radius=6)  # heavy overlap
    packed_count = len(detector.detect(packed))

    assert separated_count == 8  # well-separated: exact
    assert packed_count < separated_count  # same 8 people, packed: undercounted


def test_a_large_fused_blob_is_still_estimated_as_multiple_people():
    """Even fully merged, the blob's *area* still carries a multi-person
    estimate -- it doesn't collapse to "1 detection" just because it's one
    connected component."""
    import cv2

    frame = blank_frame(size=300)
    cv2.rectangle(frame, (50, 50), (50 + 40, 50 + 40), color=255, thickness=-1)
    true_area = int(cv2.countNonZero(frame))  # measured, not assumed -- rectangle() is corner-inclusive
    detections = BlobDetector(person_area_px=PERSON_AREA_PX, cfg=CFG).detect(frame)
    assert len(detections) == round(true_area / PERSON_AREA_PX)
    assert len(detections) > 1


def test_yolo_detector_reports_the_missing_optional_dependency_clearly():
    """This environment does not install ultralytics/torch (a multi-GB CUDA
    dependency chain) by default -- see requirements-vision.txt. The class
    still has to exist and fail with a clear, actionable message rather than
    a bare ModuleNotFoundError, and importing this module must not itself
    require ultralytics (the import is inside __init__, not at module level)."""
    with pytest.raises(ImportError, match="requirements-vision"):
        YoloDetector()
