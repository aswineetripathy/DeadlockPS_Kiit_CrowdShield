// Projecting the twin onto a phone screen.
//
// The venue is a few hundred metres of rectangles at 20.30°N, 85.84°E, and at
// that scale the curvature of the Earth is not a thing anyone can see: an
// equirectangular projection is exact to well under a pixel. This is the same
// projection the twin was generated with (`apps/api/scripts/gen_twin.py`) and
// the same one the backend inverts (`app/twin.py::to_local_m`), so the plan on
// the phone and the metres the risk engine reasons in are the same geometry.
//
// There is no basemap and nothing is fetched. The twin is cached in SQLite on
// first launch, so the map is drawable from the moment the app has ever been
// online — which is what makes PRD §10.3's airplane-mode requirement true by
// construction rather than by hoping a tile cache survived.

import type { TwinVenue, Zone } from "./types";

const M_PER_DEG_LAT = 111_320;

export interface Point {
  x: number;
  y: number;
}

export interface Rect {
  left: number;
  top: number;
  width: number;
  height: number;
}

/** A fitted mapping from [lon, lat] to pixels inside a container. */
export interface Projection {
  toPoint: (lon: number, lat: number) => Point;
  /** The screen rectangle covering a zone's polygon. */
  rectOf: (zone: Zone) => Rect;
}

interface Bounds {
  minLon: number;
  maxLon: number;
  minLat: number;
  maxLat: number;
}

/** The lon/lat bounding box of a closed ring. */
function ringBounds(ring: readonly [number, number][]): Bounds {
  let minLon = Infinity;
  let maxLon = -Infinity;
  let minLat = Infinity;
  let maxLat = -Infinity;
  for (const [lon, lat] of ring) {
    if (lon < minLon) minLon = lon;
    if (lon > maxLon) maxLon = lon;
    if (lat < minLat) minLat = lat;
    if (lat > maxLat) maxLat = lat;
  }
  return { minLon, maxLon, minLat, maxLat };
}

function venueBounds(twin: TwinVenue): Bounds {
  return ringBounds(twin.zones.flatMap((zone) => zone.polygon));
}

/** Fit the whole venue inside `width` x `height`, preserving aspect ratio.
 *
 * Aspect is preserved rather than stretched because the shape of a corridor is
 * information: PRD §4.1's cut-vertex is a *narrow* passage, and a plan that
 * squashed it to fill the screen would be drawing a different venue. The
 * leftover space is letterboxed. */
export function fitVenue(twin: TwinVenue, width: number, height: number, padding = 12): Projection {
  const { minLon, maxLon, minLat, maxLat } = venueBounds(twin);
  // The twin's own origin latitude, not the bbox's mid-latitude: this is the
  // constant `gen_twin.py` projected with and `app/twin.py::to_local_m`
  // inverts with, so the plan is that projection rather than one near it.
  const mPerDegLon = M_PER_DEG_LAT * Math.cos((twin.origin_lat * Math.PI) / 180);

  const venueW = Math.max((maxLon - minLon) * mPerDegLon, 1e-6);
  const venueH = Math.max((maxLat - minLat) * M_PER_DEG_LAT, 1e-6);

  const availW = Math.max(width - padding * 2, 1);
  const availH = Math.max(height - padding * 2, 1);
  const scale = Math.min(availW / venueW, availH / venueH); // px per metre

  // Centre the letterboxed plan.
  const offsetX = padding + (availW - venueW * scale) / 2;
  const offsetY = padding + (availH - venueH * scale) / 2;

  // Latitude increases northward, screen y increases downward.
  const toPoint = (lon: number, lat: number): Point => ({
    x: offsetX + (lon - minLon) * mPerDegLon * scale,
    y: offsetY + (maxLat - lat) * M_PER_DEG_LAT * scale,
  });

  // A zone is drawn as its bounding box. That is exact rather than approximate
  // for this venue: `gen_twin.py` authors every zone with `rect_polygon`, so
  // each ring is four axis-aligned corners and its bbox *is* the zone. A twin
  // with non-rectangular zones would draw them as their bounding boxes, which
  // is the one place this plan would need more than a `View` per zone.
  const rectOf = (zone: Zone): Rect => {
    const b = ringBounds(zone.polygon);
    // Top-left is (min lon, max lat): west edge, north edge.
    const topLeft = toPoint(b.minLon, b.maxLat);
    const bottomRight = toPoint(b.maxLon, b.minLat);
    return {
      left: topLeft.x,
      top: topLeft.y,
      width: Math.max(bottomRight.x - topLeft.x, 1),
      height: Math.max(bottomRight.y - topLeft.y, 1),
    };
  };

  return { toPoint, rectOf };
}

/** The centre of a zone, in [lon, lat]. Used to route a line between zones.
 *
 * The closing vertex is dropped first. A twin polygon is a *closed* ring — the
 * first point is repeated last — so averaging the raw array counts one corner
 * twice and pulls the centre toward it, which on a 180 m zone is a visible
 * offset in the drawn route. `app/twin.py::zone_centroid_m` drops it for the
 * same reason; this is the same centre the backend routes on. */
export function zoneCentre(zone: Zone): [number, number] {
  const ring = closedRing(zone.polygon) ? zone.polygon.slice(0, -1) : zone.polygon;
  const lon = ring.reduce((sum, [x]) => sum + x, 0) / ring.length;
  const lat = ring.reduce((sum, [, y]) => sum + y, 0) / ring.length;
  return [lon, lat];
}

function closedRing(ring: [number, number][]): boolean {
  if (ring.length < 2) return false;
  const first = ring[0];
  const last = ring[ring.length - 1];
  return first[0] === last[0] && first[1] === last[1];
}
