// Mirrors apps/dashboard/src/lib/geo.ts, which mirrors the equirectangular
// projection used to build the twin (apps/api/scripts/gen_twin.py) and its
// inverse (apps/api/app/twin.py). Kept in sync by hand across all three —
// see apps/mobile/lib/types.ts for why there's no shared package.

/** Point-in-polygon test (ray casting) against a closed [lon,lat] ring. This
 * is PRD §5.2's "on-device pipeline" first stage: nothing below this line —
 * a resolved zone_id — ever leaves the phone as a coordinate. */
export function pointInRing(pt: [number, number], ring: [number, number][]): boolean {
  const [x, y] = pt;
  let inside = false;
  for (let i = 0, j = ring.length - 2; i < ring.length - 1; j = i++) {
    const [xi, yi] = ring[i];
    const [xj, yj] = ring[j];
    const intersects = yi > y !== yj > y && x < ((xj - xi) * (y - yi)) / (yj - yi) + xi;
    if (intersects) inside = !inside;
  }
  return inside;
}

/** Which cached zone (if any) a [lon,lat] fix falls inside. Zones don't
 * overlap in the twin, so the first match is the only match. */
export function resolveZone<T extends { id: string; polygon: [number, number][] }>(
  point: [number, number],
  zones: T[],
): T | null {
  for (const zone of zones) {
    if (pointInRing(point, zone.polygon)) return zone;
  }
  return null;
}

const M_PER_DEG_LAT = 111_320;

/** Straight-line ground distance between two [lon,lat] points, in metres —
 * accurate enough at venue scale (a few hundred metres) for bucketing a
 * displacement speed; not used for anything a person could be reidentified
 * from. */
export function haversineM(a: [number, number], b: [number, number]): number {
  const [lonA, latA] = a;
  const [lonB, latB] = b;
  const mPerDegLon = M_PER_DEG_LAT * Math.cos(((latA + latB) / 2) * (Math.PI / 180));
  const dx = (lonB - lonA) * mPerDegLon;
  const dy = (latB - latA) * M_PER_DEG_LAT;
  return Math.hypot(dx, dy);
}
