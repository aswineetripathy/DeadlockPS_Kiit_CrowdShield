"""Optical flow -> floor-plane kinematics (PRD §5.3).

Each geometric claim is isolated and checked against a *known* input rather
than only through the full detect-and-track pipeline: a known flow field for
the world-projection math, a known velocity field for divergence, and only
then real Farnebäck on synthetic frames for the estimator itself. If any one
of these were wrong the full pipeline could still "look plausible" while
being numerically off -- that is exactly the failure mode isolation testing
is for.
"""

import cv2
import numpy as np
import pytest

from app.config import get_config
from app.vision.flow import FlowEngine, ZoneFlowStats
from app.vision.homography import Homography
from tests.conftest import REPO_ROOT

CALIB_PATH = REPO_ROOT / "data" / "calib" / "cam-east-corridor.homography.json"
FARNEBACK_CFG = get_config().vision.farneback


@pytest.fixture
def engine() -> FlowEngine:
    return FlowEngine(Homography.load(CALIB_PATH), FARNEBACK_CFG)


# -- Pixel flow -> floor-plane velocity --------------------------------------


def test_zero_pixel_flow_is_zero_world_velocity(engine):
    flow_px = np.zeros((engine._h, engine._w, 2))
    v = engine.velocity_field_m(flow_px, dt_seconds=1.0)
    assert np.allclose(v, 0.0)


def test_a_uniform_pixel_shift_gives_a_smaller_world_speed_near_the_camera(engine):
    """Perspective: the near end of the corridor has more pixels per metre
    (it's the larger, closer part of the frame) than the far end, so an
    identical pixel-space displacement corresponds to a *smaller* world
    displacement near the camera than far away. This is the whole reason the
    per-pixel homography projection exists instead of one global scale."""
    flow_px = np.zeros((engine._h, engine._w, 2))
    flow_px[..., 0] = 5.0  # uniform 5 px/frame rightward everywhere
    v = engine.velocity_field_m(flow_px, dt_seconds=1.0)
    near_speed = np.hypot(v[440, 320, 0], v[440, 320, 1])  # low in frame = near end
    far_speed = np.hypot(v[100, 320, 0], v[100, 320, 1])  # high in frame = far end
    assert near_speed < far_speed


def test_dt_scales_velocity_inversely(engine):
    flow_px = np.full((engine._h, engine._w, 2), 3.0)
    v1 = engine.velocity_field_m(flow_px, dt_seconds=1.0)
    v2 = engine.velocity_field_m(flow_px, dt_seconds=2.0)
    assert np.allclose(v1, v2 * 2.0, atol=1e-9)


# -- Divergence: a coordinate-independent invariant, checked as one ----------


def test_divergence_recovers_a_known_radial_expansion_field(engine):
    """v(world) = a * world_position has div.v = 2a everywhere, exactly, for
    any smooth sampling of it -- a property of divergence itself, not of this
    calibration. Constructing that field directly (bypassing Farnebäck and
    the pixel-flow conversion entirely) isolates whether divergence_field's
    Jacobian chain-rule is implemented correctly."""
    a = 0.01
    world = engine._world_at_pixel  # (h, w, 2), this camera's own geometry
    velocity_m = a * world
    div = engine.divergence_field(velocity_m)
    # Finite-difference error grows near the frame edges (one-sided
    # differences, and the homography's own distortion is most extreme at
    # the calibration boundary) -- check the interior, away from all edges.
    interior = div[60:-60, 60:-60]
    assert interior == pytest.approx(2 * a, abs=2 * a * 0.05)


def test_divergence_of_a_uniform_field_is_zero(engine):
    """A perfectly uniform velocity field (everyone moving the same way at
    the same speed) has zero divergence by definition -- no compression, no
    expansion, everywhere."""
    velocity_m = np.zeros((engine._h, engine._w, 2))
    velocity_m[..., 0] = 0.8
    div = engine.divergence_field(velocity_m)
    interior = div[60:-60, 60:-60]
    assert interior == pytest.approx(0.0, abs=1e-6)


def test_divergence_sign_matches_compression_not_expansion(engine):
    """v = -a * world_position points *inward* everywhere -- a crowd being
    squeezed toward the centre -- and must read negative (PRD §6.1:
    negative = compressing), the direction the risk model's compression term
    actually keys off (app/risk.py: max(0, -divergence))."""
    a = 0.01
    world = engine._world_at_pixel
    velocity_m = -a * world
    div = engine.divergence_field(velocity_m)
    interior = div[60:-60, 60:-60]
    assert interior == pytest.approx(-2 * a, abs=2 * a * 0.05)


# -- Zone aggregation ---------------------------------------------------------


def test_zone_stats_of_an_empty_mask_is_the_documented_zero_state(engine):
    velocity_m = np.ones((engine._h, engine._w, 2))
    divergence = np.ones((engine._h, engine._w))
    mask = np.zeros((engine._h, engine._w), dtype=bool)
    stats = engine.zone_stats(velocity_m, divergence, mask)
    assert stats == ZoneFlowStats(velocity=(0.0, 0.0), speed_var=0.0, divergence=0.0)


def test_zone_stats_mean_velocity_over_a_uniform_field_is_exact(engine):
    velocity_m = np.zeros((engine._h, engine._w, 2))
    velocity_m[..., 0] = 1.5
    velocity_m[..., 1] = -0.3
    mask = np.zeros((engine._h, engine._w), dtype=bool)
    mask[100:200, 100:200] = True
    stats = engine.zone_stats(velocity_m, np.zeros((engine._h, engine._w)), mask)
    assert stats.velocity == pytest.approx((1.5, -0.3))
    assert stats.speed_var == pytest.approx(0.0, abs=1e-9)


def test_zone_stats_speed_var_is_positive_for_a_heterogeneous_field(engine):
    """Half the zone moving one way, half the opposite way at the same speed
    -- the spatial-variance turbulence proxy has to see this as nonzero even
    though the *mean* velocity is exactly zero."""
    velocity_m = np.zeros((engine._h, engine._w, 2))
    velocity_m[:, :320, 0] = 1.0
    velocity_m[:, 320:, 0] = -1.0
    mask = np.ones((engine._h, engine._w), dtype=bool)
    stats = engine.zone_stats(velocity_m, np.zeros((engine._h, engine._w)), mask)
    assert stats.velocity[0] == pytest.approx(0.0, abs=1e-9)
    assert stats.speed_var == pytest.approx(1.0, abs=1e-6)  # mean((+-1 - 0)^2) = 1


# -- Real Farnebäck estimation, isolated from the homography ----------------


def _translating_frame_pair(shift_px: int = 6):
    """A textured square shifted `shift_px` to the right between two frames
    -- real image content, real Farnebäck, no synthetic flow field."""
    rng = np.random.default_rng(0)
    frame = (rng.random((200, 200)) * 255).astype(np.uint8)
    frame[60:140, 60:140] = (rng.random((80, 80)) * 255).astype(np.uint8)
    prev = frame.copy()
    curr = np.zeros_like(frame)
    curr[:, shift_px:] = frame[:, : frame.shape[1] - shift_px]
    return prev, curr


def test_farneback_recovers_the_direction_of_a_real_pixel_shift():
    prev, curr = _translating_frame_pair(shift_px=6)
    cfg = FARNEBACK_CFG
    flow = cv2.calcOpticalFlowFarneback(
        prev, curr, None, cfg.pyr_scale, cfg.levels, cfg.winsize, cfg.iterations, cfg.poly_n, cfg.poly_sigma, 0
    )
    region = flow[70:130, 70:130]  # interior of the textured, shifted square
    mean_flow = region.reshape(-1, 2).mean(axis=0)
    assert mean_flow[0] > 2.0  # rightward, and a meaningful fraction of the true 6px shift
    assert abs(mean_flow[1]) < mean_flow[0]  # dominated by the horizontal component
