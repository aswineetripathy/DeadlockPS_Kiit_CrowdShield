"""Synthetic camera source: Lane B driven by CTM ground truth."""

import numpy as np
import pytest

from app.config import get_config
from app.sim.engine import ZoneTick
from app.twin import Twin
from app.vision.homography import Homography
from app.vision.synthetic import MAX_RENDERED_PERSONS, SyntheticCameraSource
from tests.conftest import REPO_ROOT, TWIN_PATH

CALIB_PATH = REPO_ROOT / "data" / "calib" / "cam-east-corridor.homography.json"
DT = get_config().simulation.tick_seconds


def tick(n=0.0, velocity=(0.0, 0.0), speed_var=0.0) -> ZoneTick:
    return ZoneTick(
        zone_id="Z05",
        occupancy_inbound=n,
        occupancy_outbound=0.0,
        count=round(n),
        density=n / 720.0,
        velocity=velocity,
        speed_var=speed_var,
        divergence=0.0,
        counterflow=0.0,
        throughflow=0.0,
        motion_mix={"walking": 1.0, "jostling": 0.0, "still": 0.0},
        frustration=0.0,
        flow_in=0.0,
        flow_out=0.0,
    )


def source() -> SyntheticCameraSource:
    homography = Homography.load(CALIB_PATH)
    twin = Twin.load(TWIN_PATH)
    return SyntheticCameraSource(homography=homography, twin=twin, zone_id="Z05", person_radius_px=6, rng=np.random.default_rng(0))


# -- Population sizing --------------------------------------------------


def test_an_empty_zone_renders_a_blank_frame():
    frame = source().render(tick(n=0.0), DT)
    assert (frame == 0).all()


def test_frame_shape_matches_the_camera_calibration():
    src = source()
    frame = src.render(tick(n=10.0), DT)
    assert frame.shape == (src.homography.calibration.frame_height, src.homography.calibration.frame_width)


def test_rendered_population_grows_with_occupancy():
    src = source()
    sparse = (src.render(tick(n=5.0), DT) > 0).sum()
    src.reset()
    dense = (src.render(tick(n=200.0), DT) > 0).sum()
    assert dense > sparse


def test_population_is_capped_for_performance_at_extreme_density():
    """A cap on how many blobs get *drawn* is documented as a performance
    device, not a truth change -- it must never silently crash or hang on a
    zone at full jam capacity (up to ~5760 at Z05's 8 p/m^2 ceiling)."""
    src = source()
    frame = src.render(tick(n=6000.0), DT)
    assert frame is not None
    assert frame.shape == (src.homography.calibration.frame_height, src.homography.calibration.frame_width)


# -- Positions stay inside the zone's own mask -------------------------


def test_every_dot_centre_is_sampled_from_within_the_zones_mask():
    """Positions are sampled from the mask's own interior pixels, so every
    dot's *centre* is guaranteed inside the zone -- a drawn circle's radius
    can still spill a few pixels past the polygon edge near the boundary,
    which is realistic (a real person near a zone line straddles it too) and
    is not what this checks."""
    src = source()
    src.render(tick(n=150.0), DT)
    centres_px = np.round(src.homography.to_image(src._positions_world)).astype(int)
    h, w = src._frame_shape
    in_bounds = (centres_px[:, 0] >= 0) & (centres_px[:, 0] < w) & (centres_px[:, 1] >= 0) & (centres_px[:, 1] < h)
    assert in_bounds.all()
    assert src._mask[centres_px[in_bounds, 1], centres_px[in_bounds, 0]].all()


def test_rendered_pixels_stay_close_to_the_mask_not_scattered_across_the_frame():
    """A weaker, still-meaningful spatial check: the drawn silhouette (which
    can extend one radius past a boundary pixel) should sit within a modest
    dilation of the mask, not land anywhere in the frame."""
    import cv2

    src = source()
    frame = src.render(tick(n=150.0), DT)
    kernel = np.ones((2 * 6 + 3, 2 * 6 + 3), dtype=np.uint8)  # a bit more than one person-radius
    dilated_mask = cv2.dilate(src._mask.astype(np.uint8), kernel).astype(bool)
    ys, xs = np.where(frame > 0)
    assert dilated_mask[ys, xs].all()


# -- Frame-to-frame continuity (what makes optical flow meaningful) ------


def test_dots_persist_and_drift_rather_than_re_randomising_each_frame():
    """If positions were independently re-rolled every call, two consecutive
    frames of a moving crowd would look like unrelated noise -- there would
    be nothing for optical flow to lock onto, the same as a real camera
    between two unrelated images. Checked by asserting the reported world
    positions after one small step are *close to* the previous ones plus the
    known drift, not just "different"."""
    src = source()
    src.render(tick(n=50.0, velocity=(0.0, 1.0), speed_var=0.0), DT)
    before = src._positions_world.copy()
    src.render(tick(n=50.0, velocity=(0.0, 1.0), speed_var=0.0), DT)
    after = src._positions_world
    # Same population size, and each surviving dot moved by ~velocity*dt in y.
    assert len(after) == len(before)
    assert np.median(after[:, 1] - before[:, 1]) == pytest.approx(1.0 * DT, abs=0.05)


def test_zero_speed_var_produces_no_jitter():
    src = source()
    src.render(tick(n=50.0, velocity=(0.0, 0.0), speed_var=0.0), DT)
    before = src._positions_world.copy()
    src.render(tick(n=50.0, velocity=(0.0, 0.0), speed_var=0.0), DT)
    after = src._positions_world
    assert np.allclose(after, before)


def test_positive_speed_var_produces_positional_jitter():
    src = source()
    src.render(tick(n=200.0, velocity=(0.0, 0.0), speed_var=0.5), DT)
    before = src._positions_world.copy()
    src.render(tick(n=200.0, velocity=(0.0, 0.0), speed_var=0.5), DT)
    after = src._positions_world
    assert not np.allclose(after, before)


def test_reset_drops_positional_history():
    src = source()
    src.render(tick(n=50.0), DT)
    assert src._positions_world is not None
    src.reset()
    assert src._positions_world is None


def test_a_shrinking_population_removes_dots_rather_than_erroring():
    src = source()
    src.render(tick(n=300.0), DT)
    frame = src.render(tick(n=20.0), DT)
    assert len(src._positions_world) == 20
    assert frame is not None
