"""Homography: image pixels <-> venue metres (PRD §5.3)."""

import numpy as np
import pytest

from app.twin import Twin
from app.vision.homography import CameraCalibration, Homography
from tests.conftest import REPO_ROOT

CALIB_PATH = REPO_ROOT / "data" / "calib" / "cam-east-corridor.homography.json"


@pytest.fixture
def homography() -> Homography:
    return Homography.load(CALIB_PATH)


def test_calibration_loads_and_matches_the_venue():
    calib = CameraCalibration.load(CALIB_PATH)
    assert calib.camera_id == "cam-east-corridor"
    assert calib.zone_ids == ["Z05"]
    assert len(calib.image_points) == 4
    assert len(calib.world_points_m) == 4


def test_control_points_round_trip_to_the_millimetre(homography):
    """The four points the homography is fit *from* must map back onto
    themselves — this is what "the transform recovers the calibration"
    means, checked as a number rather than assumed."""
    img = np.array(homography.calibration.image_points)
    world = np.array(homography.calibration.world_points_m)
    assert np.abs(homography.to_world(img) - world).max() < 1e-3
    assert np.abs(homography.to_image(world) - img).max() < 1e-2


def test_an_interior_point_round_trips_exactly():
    """A point that is not one of the four calibration points still has to
    survive image->world->image, which is what makes this a real projective
    inverse rather than a lookup table over the four corners."""
    h = Homography.load(CALIB_PATH)
    world_pt = np.array([[1.2, 140.0]])
    img_pt = h.to_image(world_pt)
    back = h.to_world(img_pt)
    assert np.abs(back - world_pt).max() < 1e-6


def test_the_corridor_centreline_maps_to_the_frame_centre_by_symmetry(homography):
    """The calibration's image points are left-right symmetric about the
    corridor's centreline (x=0), so world x=0 must map to image x=frame_width/2
    at every y — a property of the specific calibration, not of homographies
    in general, and a good tripwire if someone edits the calibration file."""
    centreline = np.array([[0.0, 90.5], [0.0, 150.0], [0.0, 209.5]])
    img = homography.to_image(centreline)
    assert np.allclose(img[:, 0], homography.calibration.frame_width / 2, atol=1e-6)


def test_the_far_end_of_the_corridor_is_higher_in_frame_than_the_near_end(homography):
    """Sanity check on the calibration's own perspective story: the far
    (y=210) end should render nearer the top of the frame (smaller pixel y)
    than the near (y=90) end, matching the camera looking away down the
    corridor."""
    near = homography.to_image(np.array([[0.0, 91.0]]))
    far = homography.to_image(np.array([[0.0, 209.0]]))
    assert far[0, 1] < near[0, 1]


def test_zone_mask_covers_a_plausible_fraction_of_the_frame(homography, twin):
    poly_m = [twin.to_local_m(lon, lat) for lon, lat in twin.zone("Z05").polygon[:-1]]
    mask = homography.zone_mask(poly_m)
    assert mask.shape == (homography.calibration.frame_height, homography.calibration.frame_width)
    assert mask.dtype == bool
    fraction = mask.sum() / mask.size
    assert 0.1 < fraction < 0.8  # corridor fills a meaningful but not total part of frame


def test_zone_mask_is_roughly_centred_on_the_symmetric_calibration(homography, twin):
    poly_m = [twin.to_local_m(lon, lat) for lon, lat in twin.zone("Z05").polygon[:-1]]
    mask = homography.zone_mask(poly_m)
    xs = np.where(mask.any(axis=0))[0]
    centre_x = (xs.min() + xs.max()) / 2
    assert abs(centre_x - homography.calibration.frame_width / 2) < 5


def test_local_area_scale_is_larger_at_the_far_end_than_the_near_end(homography):
    """Fewer world metres per pixel near the camera (higher resolution close
    up) means fewer m^2 per px^2 there too -- the far end of the corridor,
    at lower pixel resolution, represents *more* world area per pixel."""
    near_scale = homography.local_area_scale_m2_per_px2((0.0, 95.0))
    far_scale = homography.local_area_scale_m2_per_px2((0.0, 205.0))
    assert far_scale > near_scale


def test_local_area_scale_recovers_a_sensible_person_silhouette_size(homography, twin):
    """A person's assumed 0.25 m^2 footprint, converted through the local
    scale at Z05's centroid, should land at a plausible few-to-dozens-of-
    pixels silhouette for a 640x480 frame -- not a single pixel, and not
    thousands (either would mean the calibration or this helper is wrong)."""
    scale = homography.local_area_scale_m2_per_px2(twin.zone_centroid_m("Z05"))
    person_area_px = 0.25 / scale
    assert 2 < person_area_px < 500


def test_a_bad_calibration_file_raises_at_load_not_at_first_use(tmp_path):
    """Four collinear points give findHomography nothing to solve -- this
    must fail loudly when the camera starts, not silently on the first
    frame."""
    import json

    bad = {
        "camera_id": "cam-broken",
        "zone_ids": ["Z05"],
        "frame_width": 640,
        "frame_height": 480,
        "image_points": [[0, 0], [1, 0], [2, 0], [3, 0]],
        "world_points_m": [[0, 0], [1, 0], [2, 0], [3, 0]],
    }
    path = tmp_path / "bad.json"
    path.write_text(json.dumps(bad))
    with pytest.raises(ValueError):
        Homography.load(path)
