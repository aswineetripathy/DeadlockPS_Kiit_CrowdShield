// Mirrors the equirectangular projection used to build the twin
// (apps/api/scripts/gen_twin.py) and its inverse (apps/api/app/twin.py).
// Reads the origin from the live TwinVenue rather than a hardcoded literal,
// so there is one source of truth for the projection, not three.
const M_PER_DEG_LAT = 111_320;

export function makeLocalFrame(originLon: number, originLat: number) {
  const mPerDegLon = M_PER_DEG_LAT * Math.cos((originLat * Math.PI) / 180);
  return {
    toLocalM(lon: number, lat: number): [number, number] {
      return [(lon - originLon) * mPerDegLon, (lat - originLat) * M_PER_DEG_LAT];
    },
    toLonLat(x: number, y: number): [number, number] {
      return [originLon + x / mPerDegLon, originLat + y / M_PER_DEG_LAT];
    },
  };
}

export function ringCentroid(ring: [number, number][]): [number, number] {
  const pts = ring.slice(0, -1);
  const cx = pts.reduce((s, p) => s + p[0], 0) / pts.length;
  const cy = pts.reduce((s, p) => s + p[1], 0) / pts.length;
  return [cx, cy];
}

/** Point-in-polygon test (ray casting) against a closed [lon,lat] ring. */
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
