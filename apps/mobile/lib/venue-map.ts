// Map helpers shared by the Map screen and the Safe Route screen.
//
// Extracted so both frame the venue identically: a route drawn at a different
// zoom from the map it was picked on is a small thing that makes an app feel
// untrustworthy, and this is a five-line function to share.

import type { TwinVenue } from "./types";

export interface Region {
  latitude: number;
  longitude: number;
  latitudeDelta: number;
  longitudeDelta: number;
}

/** The whole venue, with a little air around it. */
export function regionFromTwin(twin: TwinVenue): Region {
  let minLon = Infinity;
  let maxLon = -Infinity;
  let minLat = Infinity;
  let maxLat = -Infinity;
  for (const zone of twin.zones) {
    for (const [lon, lat] of zone.polygon) {
      minLon = Math.min(minLon, lon);
      maxLon = Math.max(maxLon, lon);
      minLat = Math.min(minLat, lat);
      maxLat = Math.max(maxLat, lat);
    }
  }
  const pad = 1.3;
  return {
    latitude: (minLat + maxLat) / 2,
    longitude: (minLon + maxLon) / 2,
    latitudeDelta: (maxLat - minLat) * pad,
    longitudeDelta: (maxLon - minLon) * pad,
  };
}
