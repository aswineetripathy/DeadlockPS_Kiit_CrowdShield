"""Vision worker: detection + flow + homography -> per-zone Observations."""

from datetime import datetime, timedelta, timezone

import cv2
import numpy as np
import pytest

from app.config import get_config
from app.twin import Twin
from app.vision.detect import BlobDetector
from app.vision.flow import FlowEngine
from app.vision.homography import Homography
from app.vision.worker import VisionWorker
from tests.conftest import REPO_ROOT, TWIN_PATH

CALIB_PATH = REPO_ROOT / "data" / "calib" / "cam-east-corridor.homography.json"
CFG = get_config().vision
DOT_RADIUS = 6
NOW = datetime(2026, 8, 19, 12, 0, 0, tzinfo=timezone.utc)


def _person_area_px() -> float:
    return np.pi * DOT_RADIUS**2


def _worker() -> VisionWorker:
    homography = Homography.load(CALIB_PATH)
    twin = Twin.load(TWIN_PATH)
    detector = BlobDetector(person_area_px=_person_area_px(), cfg=CFG.blob_detector)
    flow_engine = FlowEngine(homography, CFG.farneback)
    return VisionWorker(homography=homography, flow_engine=flow_engine, detector=detector, twin=twin, cfg=CFG)


def _frame(w=640, h=480) -> np.ndarray:
    return np.zeros((h, w), dtype=np.uint8)


def _draw_dots(frame: np.ndarray, positions: list[tuple[int, int]]) -> np.ndarray:
    out = frame.copy()
    for x, y in positions:
        cv2.circle(out, (x, y), DOT_RADIUS, color=255, thickness=-1)
    return out


# Interior points of Z05's mask, comfortably away from the trapezoid's edges
# (see the calibration file docstring / test_homography for the geometry).
INTERIOR_DOTS = [(280, 280), (320, 280), (360, 280), (300, 320), (340, 320)]


# -- Basics ------------------------------------------------------------------


def test_the_first_frame_produces_no_observations():
    """Nothing to diff against yet -- optical flow needs a previous frame."""
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)
    assert worker.process_frame(frame, NOW) == []


def test_a_second_frame_emits_exactly_two_observations_per_covered_zone():
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)
    worker.process_frame(frame, NOW)
    obs = worker.process_frame(frame, NOW + timedelta(seconds=1))
    assert len(obs) == 2  # Z05 is the only zone this camera covers
    kinds = {("count" if o.count is not None else "flow") for o in obs}
    assert kinds == {"count", "flow"}


def test_both_observations_share_source_id_and_modality():
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)
    worker.process_frame(frame, NOW)
    obs = worker.process_frame(frame, NOW + timedelta(seconds=1))
    assert {o.source_id for o in obs} == {"cam-east-corridor"}
    assert {o.modality for o in obs} == {"vision"}


def test_count_observation_carries_no_flow_fields_and_vice_versa():
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)
    worker.process_frame(frame, NOW)
    obs = worker.process_frame(frame, NOW + timedelta(seconds=1))
    count_obs = next(o for o in obs if o.count is not None)
    flow_obs = next(o for o in obs if o.count is None)
    assert count_obs.velocity is None and count_obs.speed_var is None and count_obs.divergence is None
    assert flow_obs.density is None


# -- Detection --------------------------------------------------------------


def test_count_matches_the_number_of_interior_dots():
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)
    worker.process_frame(frame, NOW)
    obs = worker.process_frame(frame, NOW + timedelta(seconds=1))
    count_obs = next(o for o in obs if o.count is not None)
    assert count_obs.count == len(INTERIOR_DOTS)


def test_density_is_count_over_the_zones_real_area():
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)
    worker.process_frame(frame, NOW)
    obs = worker.process_frame(frame, NOW + timedelta(seconds=1))
    count_obs = next(o for o in obs if o.count is not None)
    z05_area = worker.twin.zone("Z05").area_m2
    assert count_obs.density == pytest.approx(len(INTERIOR_DOTS) / z05_area)


def test_a_dot_outside_the_zone_mask_is_not_counted():
    worker = _worker()
    # (10, 10) is a corner of the frame, well outside Z05's trapezoid.
    frame = _draw_dots(_frame(), INTERIOR_DOTS + [(10, 10)])
    worker.process_frame(frame, NOW)
    obs = worker.process_frame(frame, NOW + timedelta(seconds=1))
    count_obs = next(o for o in obs if o.count is not None)
    assert count_obs.count == len(INTERIOR_DOTS)


# -- Flow direction -----------------------------------------------------------


def test_dots_moving_toward_the_far_end_read_a_positive_world_velocity():
    """Moving up-frame (decreasing pixel y) is moving toward the corridor's
    far end (increasing world y) under this calibration -- verified directly
    against the homography in test_homography.py's perspective test. Here
    it has to come out the other end of real detection + real Farnebäck."""
    worker = _worker()
    frame1 = _draw_dots(_frame(), INTERIOR_DOTS)
    shifted = [(x, y - 8) for x, y in INTERIOR_DOTS]
    frame2 = _draw_dots(_frame(), shifted)
    worker.process_frame(frame1, NOW)
    obs = worker.process_frame(frame2, NOW + timedelta(seconds=1))
    flow_obs = next(o for o in obs if o.count is None)
    assert flow_obs.velocity[1] > 0


def test_stationary_dots_read_near_zero_velocity():
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)
    worker.process_frame(frame, NOW)
    obs = worker.process_frame(frame, NOW + timedelta(seconds=1))
    flow_obs = next(o for o in obs if o.count is None)
    assert abs(flow_obs.velocity[0]) < 0.3
    assert abs(flow_obs.velocity[1]) < 0.3


# -- Saturation confidence ----------------------------------------------------


def test_count_confidence_is_full_below_saturation():
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)  # sparse -- well below saturation
    worker.process_frame(frame, NOW)
    obs = worker.process_frame(frame, NOW + timedelta(seconds=1))
    count_obs = next(o for o in obs if o.count is not None)
    assert count_obs.confidence == pytest.approx(1.0)


def test_flow_confidence_never_drops_with_density():
    """PRD §5.3: optical flow does not saturate -- flow confidence is flat
    regardless of how packed the zone reads."""
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)
    worker.process_frame(frame, NOW)
    obs = worker.process_frame(frame, NOW + timedelta(seconds=1))
    flow_obs = next(o for o in obs if o.count is None)
    assert flow_obs.confidence == pytest.approx(CFG.flow_confidence)


def test_count_confidence_function_is_full_at_and_below_saturation():
    worker = _worker()
    assert worker._count_confidence(CFG.saturation_density_pm2 * 0.5) == pytest.approx(1.0)
    assert worker._count_confidence(CFG.saturation_density_pm2) == pytest.approx(1.0)


def test_count_confidence_function_ramps_to_the_floor_by_2x_saturation():
    worker = _worker()
    sat = CFG.saturation_density_pm2
    just_over = worker._count_confidence(sat * 1.1)
    at_double = worker._count_confidence(sat * 2.0)
    far_beyond = worker._count_confidence(sat * 5.0)
    assert CFG.count_confidence_floor < just_over < 1.0
    assert at_double == pytest.approx(CFG.count_confidence_floor)
    assert far_beyond == pytest.approx(CFG.count_confidence_floor)  # clamped, not negative
    assert just_over > at_double  # monotonic ramp, not a step


def test_a_genuinely_crush_dense_frame_reads_reduced_count_confidence():
    """A camera watching 120 m of corridor at 640x480 has finite pixel
    resolution: a `person_area_px` sized for a *resolvable individual* limits
    how many blob-counted "people" the zone's pixel mask can ever represent,
    the same way a real camera's resolution limits how many people you can
    make out once they are pressed together at the far end of a long shot.
    This test uses a smaller person-silhouette assumption (a tighter camera
    crop, effectively) specifically so the saturation regime is reachable
    within one frame's pixel budget -- the other worker tests' radius=6 dots
    are sized for the *sparse, resolvable* regime those tests exercise."""
    homography = Homography.load(CALIB_PATH)
    twin = Twin.load(TWIN_PATH)
    small_person_area = np.pi * 2**2
    detector = BlobDetector(person_area_px=small_person_area, cfg=CFG.blob_detector)
    worker = VisionWorker(
        homography=homography, flow_engine=FlowEngine(homography, CFG.farneback), detector=detector, twin=twin, cfg=CFG
    )

    sparse = _draw_dots(_frame(), [(300, 280)])
    packed = _frame()
    cv2.rectangle(packed, (220, 140), (480, 440), color=255, thickness=-1)  # solid crush block

    worker.process_frame(sparse, NOW)
    sparse_obs = worker.process_frame(sparse, NOW + timedelta(seconds=1))
    worker.reset()
    worker.process_frame(packed, NOW)
    packed_obs = worker.process_frame(packed, NOW + timedelta(seconds=1))

    sparse_count = next(o for o in sparse_obs if o.count is not None)
    packed_count = next(o for o in packed_obs if o.count is not None)
    assert sparse_count.density <= CFG.saturation_density_pm2
    assert sparse_count.confidence == pytest.approx(1.0)
    assert packed_count.density > CFG.saturation_density_pm2
    assert packed_count.confidence < 1.0
    assert packed_count.confidence >= CFG.count_confidence_floor


# -- reset() ------------------------------------------------------------------


def test_reset_drops_frame_state_so_the_next_call_is_treated_as_first():
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)
    worker.process_frame(frame, NOW)
    worker.reset()
    assert worker.process_frame(frame, NOW + timedelta(seconds=1)) == []


def test_a_non_positive_dt_produces_no_flow_observations():
    """A duplicate or out-of-order timestamp must not divide by zero or a
    negative interval -- it should simply skip flow for that pair."""
    worker = _worker()
    frame = _draw_dots(_frame(), INTERIOR_DOTS)
    worker.process_frame(frame, NOW)
    assert worker.process_frame(frame, NOW) == []  # same timestamp, dt=0
