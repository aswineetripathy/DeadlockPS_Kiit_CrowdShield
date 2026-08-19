"""
Dense optical flow -> floor-plane v-bar, sigma^2_v, div.v (PRD §5.3).

**Why optical flow and not tracking.** Multi-object tracking in dense crowds
is fragile, slow, and — critically — re-identifies individuals, which PRD
§12.1 promises never to do. Farnebäck dense flow yields exactly the three
quantities the risk model needs with no identity, no training, and real-time
CPU performance.

**Converting pixel flow to floor-plane velocity.** For each pixel, transform
both its position and its position-plus-flow through the homography and take
the world-space difference over dt — this is exact under the same planar-
ground assumption the homography itself makes, and it is what correctly
handles perspective foreshortening: a fixed pixel displacement near the
camera is a larger world displacement than the same pixel displacement far
away, and this method gets that right pixel by pixel rather than applying one
global scale factor.

**Divergence, correctly, not approximately.** div.v = dvx/dWx + dvy/dWy is a
derivative with respect to *world* coordinates. `np.gradient` on the velocity
field only gives derivatives with respect to *pixel* coordinates. The two are
related by the chain rule through the homography's own local Jacobian
J = d(world)/d(pixel) (itself position-dependent under a projective map, not
a constant): d(v)/d(world) = d(v)/d(pixel) . J^-1, and div.v is the trace of
that. Skipping this and using a single global metres-per-pixel scale is only
correct for a homography with no perspective distortion at all — i.e. never,
for a real oblique camera — so it is not the shortcut taken here.
"""

from __future__ import annotations

from dataclasses import dataclass

import cv2
import numpy as np

from app.config import FarnebackConfig
from app.vision.homography import Homography


@dataclass(frozen=True)
class ZoneFlowStats:
    velocity: tuple[float, float]  # v-bar, m/s, floor-plane
    speed_var: float  # sigma^2_v, (m/s)^2 -- spatial variance of the flow field within the zone
    divergence: float  # grad.v, s^-1 (negative = compressing)


class FlowEngine:
    """Owns one camera's static geometry (the pixel<->world Jacobian) so it is
    computed once at construction, not re-derived every frame — it depends
    only on the calibration, never on the image content."""

    def __init__(self, homography: Homography, cfg: FarnebackConfig):
        self.homography = homography
        self.cfg = cfg
        h = homography.calibration.frame_height
        w = homography.calibration.frame_width
        self._h, self._w = h, w
        self._pixel_grid = _pixel_grid(w, h)
        self._world_at_pixel = homography.to_world(self._pixel_grid).reshape(h, w, 2)
        self._jacobian_inv = _pixel_to_world_jacobian_inverse(homography, self._pixel_grid, h, w)

    def compute_flow_px(self, prev_gray: np.ndarray, curr_gray: np.ndarray) -> np.ndarray:
        """Raw Farnebäck flow, pixels/frame. Exposed separately from
        `velocity_field_m` so a caller (or a test) can inspect the raw
        estimate before it goes through the floor-plane conversion."""
        c = self.cfg
        return cv2.calcOpticalFlowFarneback(
            prev_gray, curr_gray, None, c.pyr_scale, c.levels, c.winsize, c.iterations, c.poly_n, c.poly_sigma, 0
        )

    def velocity_field_m(self, flow_px: np.ndarray, dt_seconds: float) -> np.ndarray:
        """(h, w, 2) floor-plane velocity, m/s, one vector per source pixel."""
        displaced = self._pixel_grid + flow_px.reshape(-1, 2)
        world_displaced = self.homography.to_world(displaced).reshape(self._h, self._w, 2)
        return (world_displaced - self._world_at_pixel) / dt_seconds

    def divergence_field(self, velocity_m: np.ndarray) -> np.ndarray:
        """(h, w) div.v in world units, s^-1, via the chain rule described in
        the module docstring."""
        vx, vy = velocity_m[..., 0], velocity_m[..., 1]
        dvx_dpx, dvx_dpy = np.gradient(vx, axis=1), np.gradient(vx, axis=0)
        dvy_dpx, dvy_dpy = np.gradient(vy, axis=1), np.gradient(vy, axis=0)
        # G[y,x] = [[dvx/dpx, dvx/dpy], [dvy/dpx, dvy/dpy]]; world-space
        # gradient = G @ J^-1; divergence = trace of that.
        g = np.stack(
            [np.stack([dvx_dpx, dvx_dpy], axis=-1), np.stack([dvy_dpx, dvy_dpy], axis=-1)], axis=-2
        )
        world_grad = g @ self._jacobian_inv
        return world_grad[..., 0, 0] + world_grad[..., 1, 1]

    def zone_stats(self, velocity_m: np.ndarray, divergence: np.ndarray, mask: np.ndarray) -> ZoneFlowStats:
        pts = velocity_m[mask]
        if len(pts) == 0:
            return ZoneFlowStats(velocity=(0.0, 0.0), speed_var=0.0, divergence=0.0)
        mean_v = pts.mean(axis=0)
        speed_var = float(((pts - mean_v) ** 2).sum(axis=1).mean())
        zone_divergence = float(divergence[mask].mean())
        return ZoneFlowStats(velocity=(float(mean_v[0]), float(mean_v[1])), speed_var=speed_var, divergence=zone_divergence)


def _pixel_grid(w: int, h: int) -> np.ndarray:
    ys, xs = np.mgrid[0:h, 0:w]
    return np.stack([xs.ravel(), ys.ravel()], axis=1).astype(np.float64)


def _pixel_to_world_jacobian_inverse(homography: Homography, pixel_grid: np.ndarray, h: int, w: int) -> np.ndarray:
    """(h, w, 2, 2) inverse Jacobian of image->world at every pixel, via a
    1-pixel central finite difference. Static per camera — computed once."""
    eps = 1.0
    step_x = pixel_grid + np.array([eps, 0.0])
    step_y = pixel_grid + np.array([0.0, eps])
    base = homography.to_world(pixel_grid)
    d_dx = (homography.to_world(step_x) - base) / eps  # dWorld/dpx, shape (N, 2)
    d_dy = (homography.to_world(step_y) - base) / eps  # dWorld/dpy, shape (N, 2)
    jacobian = np.stack([d_dx, d_dy], axis=-1).reshape(h, w, 2, 2)  # columns: d/dpx, d/dpy
    return np.linalg.inv(jacobian)
