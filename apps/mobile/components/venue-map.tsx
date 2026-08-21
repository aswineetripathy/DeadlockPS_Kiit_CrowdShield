// The venue drawn as a plan, from the twin's own geometry.
//
// **There is no map library here, and no basemap.** The venue is 540 m x 450 m
// of axis-aligned rectangles; drawing it needs fourteen positioned views and a
// projection, not a geospatial engine. What that buys, in order of how much it
// matters:
//
//  1. **It works in airplane mode, by construction.** PRD §10.3 requires the
//     map to render with no connectivity. With tiles that is a promise about
//     somebody's cache; with a drawn plan there is nothing to fetch, ever. The
//     twin is already cached in SQLite on first launch (lib/db.ts), so the map
//     is drawable from the moment the app has been online once.
//  2. **No API key, no billing, no third-party account.** The previous
//     implementation rendered through `react-native-maps`, which on Android is
//     the Google Maps SDK: it refuses to initialise without a key and throws
//     `IllegalStateException` from native during view attachment — a hard
//     dependency on a billed Google Cloud project for the ability to draw
//     rectangles the app already has the coordinates for.
//  3. **No native module**, so this runs in Expo Go and in an already-installed
//     development build, with no rebuild. That closes the last gap in the rule
//     stated in docs/COMPANION.md §5: the app now owns exactly one lazily
//     loaded native dependency (`lib/notify.ts`), not two.
//
// The cost is real and worth stating: there is no satellite or street imagery
// under the venue, so a visitor loses outside-world context. At venue scale
// that was never the answer to "where do I go" — the twin is the ground truth,
// and PRD §10.1 asks for "venue map, zones risk-coloured, your position",
// which is exactly what a plan is.
//
// The props are unchanged from the react-native-maps implementation, so the
// Map and Safe Route screens did not change when this was swapped underneath
// them. That was the point of giving this module a narrow interface.

import { useMemo, useState } from "react";
import {
  Pressable,
  StyleSheet,
  Text,
  View,
  type LayoutChangeEvent,
  type StyleProp,
  type ViewStyle,
} from "react-native";

import { C } from "../lib/ui";
import { fitVenue, zoneCentre, type Rect } from "../lib/venue-map";
import type { TwinVenue } from "../lib/types";

export interface LatLng {
  latitude: number;
  longitude: number;
}

export interface VenueMapProps {
  twin: TwinVenue;
  /** Fill for one zone, including alpha. */
  fillColor: (zoneId: string) => string;
  strokeColor?: (zoneId: string) => string;
  strokeWidth?: (zoneId: string) => number;
  onZonePress?: (zoneId: string) => void;
  /** An optional route drawn over the zones (the Safe Route screen). */
  polyline?: LatLng[];
  style?: StyleProp<ViewStyle>;
}

/** Below this a zone label is unreadable, and an unreadable label is worse
 * than none: it turns the plan into noise. */
const MIN_LABEL_WIDTH = 54;
const MIN_LABEL_HEIGHT = 22;

/** A minimum drawn size for a zone, in pixels.
 *
 * PRD §4.1's East Corridor is 6 m wide and is the single most important zone
 * in the venue — it is the cut-vertex the whole scenario turns on. Projected
 * true-to-scale onto a phone it is about four pixels, most of which its own
 * border would consume, leaving a zone whose risk colour cannot be seen and
 * whose tap target does not exist. So a zone is never drawn thinner than this,
 * grown symmetrically about its centre. It is the same minimum-symbol-size
 * rule any printed map applies to a footpath, and it is the only place the
 * plan departs from the twin's metres. */
const MIN_ZONE_PX = 16;

const ROUTE_THICKNESS = 4;

export function VenueMap({
  twin,
  fillColor,
  strokeColor,
  strokeWidth,
  onZonePress,
  polyline,
  style,
}: VenueMapProps) {
  const [size, setSize] = useState<{ width: number; height: number } | null>(null);

  const onLayout = (event: LayoutChangeEvent) => {
    const { width, height } = event.nativeEvent.layout;
    // Only re-fit on a real change; layout fires on every parent re-render,
    // and re-projecting fourteen rectangles per frame is pointless work.
    setSize((prev) =>
      prev && Math.abs(prev.width - width) < 1 && Math.abs(prev.height - height) < 1
        ? prev
        : { width, height },
    );
  };

  return (
    <View style={[styles.container, style]} onLayout={onLayout}>
      {size && size.width > 0 && size.height > 0 ? (
        <Plan
          twin={twin}
          width={size.width}
          height={size.height}
          fillColor={fillColor}
          strokeColor={strokeColor}
          strokeWidth={strokeWidth}
          onZonePress={onZonePress}
          polyline={polyline}
        />
      ) : null}
    </View>
  );
}

function Plan({
  twin,
  width,
  height,
  fillColor,
  strokeColor,
  strokeWidth,
  onZonePress,
  polyline,
}: Omit<VenueMapProps, "style"> & { width: number; height: number }) {
  // Geometry depends only on the twin and the box; the colours change every
  // poll and must not drag the projection through with them.
  const projection = useMemo(() => fitVenue(twin, width, height), [twin, width, height]);
  const placed = useMemo(
    () => twin.zones.map((zone) => ({ zone, rect: atLeast(projection.rectOf(zone), MIN_ZONE_PX) })),
    [twin, projection],
  );
  const legs = useMemo(() => routeLegs(polyline, projection), [polyline, projection]);

  return (
    <>
      {placed.map(({ zone, rect }) => {
        const labelled = rect.width >= MIN_LABEL_WIDTH && rect.height >= MIN_LABEL_HEIGHT;
        return (
          <Pressable
            key={zone.id}
            accessibilityRole={onZonePress ? "button" : "image"}
            accessibilityLabel={zone.name}
            onPress={onZonePress ? () => onZonePress(zone.id) : undefined}
            style={[
              styles.zone,
              {
                left: rect.left,
                top: rect.top,
                width: rect.width,
                height: rect.height,
                backgroundColor: fillColor(zone.id),
                borderColor: strokeColor?.(zone.id) ?? C.line,
                // Clamped, so a narrow zone keeps its fill: in React Native the
                // border grows inward, and an unclamped 3 px "this is your
                // zone" outline on a 16 px corridor is a zone with no colour.
                borderWidth: Math.min(
                  strokeWidth?.(zone.id) ?? 1,
                  Math.max(1, Math.floor(Math.min(rect.width, rect.height) / 5)),
                ),
              },
            ]}
          >
            {labelled ? (
              <Text style={styles.zoneLabel} numberOfLines={2}>
                {zone.name}
              </Text>
            ) : null}
          </Pressable>
        );
      })}

      {/* The route, as straight segments between zone centres. Each leg is a
          thin view rotated to its bearing — a line needs no drawing library,
          which is what keeps this plan free of a native dependency. */}
      {legs.map((leg) => (
        <View
          key={`leg-${leg.index}`}
          pointerEvents="none"
          style={[
            styles.routeLeg,
            {
              left: leg.midX - leg.length / 2,
              top: leg.midY - ROUTE_THICKNESS / 2,
              width: leg.length,
              transform: [{ rotate: `${leg.bearingDeg}deg` }],
            },
          ]}
        />
      ))}

      {/* Waypoints, so the line reads as a sequence of zones rather than a
          bare stroke. The *first* is the emphasised one — it is where the
          person holding the phone is, which is the one end of the route this
          component can be certain of. The far end is deliberately not marked
          as an exit: a route out of the venue ends at `OUTSIDE`, which is not
          a zone and has no polygon, so the caller cannot include it and the
          line stops at the last zone inside the fence. Drawing a destination
          marker there would name the wrong place. */}
      {legs.length > 0 && polyline
        ? polyline.map((point, index) => {
            const p = projection.toPoint(point.longitude, point.latitude);
            const radius = index === 0 ? 8 : 5;
            return (
              <View
                key={`stop-${index}`}
                pointerEvents="none"
                style={[
                  styles.routeStop,
                  index === 0 && styles.routeStopStart,
                  { left: p.x - radius, top: p.y - radius },
                ]}
              />
            );
          })
        : null}
    </>
  );
}

interface RouteLeg {
  index: number;
  midX: number;
  midY: number;
  length: number;
  bearingDeg: number;
}

/** Project a lat/lng route into rotated-bar geometry. Degenerate legs — two
 * consecutive waypoints that land on the same pixel — are dropped rather than
 * drawn as a dot, which would read as a waypoint that isn't there. */
function routeLegs(
  polyline: LatLng[] | undefined,
  projection: { toPoint: (lon: number, lat: number) => { x: number; y: number } },
): RouteLeg[] {
  if (!polyline || polyline.length < 2) return [];
  const out: RouteLeg[] = [];
  for (let index = 0; index < polyline.length - 1; index += 1) {
    const a = projection.toPoint(polyline[index].longitude, polyline[index].latitude);
    const b = projection.toPoint(polyline[index + 1].longitude, polyline[index + 1].latitude);
    const dx = b.x - a.x;
    const dy = b.y - a.y;
    const length = Math.hypot(dx, dy);
    if (length < 1) continue;
    out.push({
      index,
      midX: a.x + dx / 2,
      midY: a.y + dy / 2,
      length,
      bearingDeg: (Math.atan2(dy, dx) * 180) / Math.PI,
    });
  }
  return out;
}

/** Grow a rectangle about its centre until neither side is below `min`. */
function atLeast(rect: Rect, min: number): Rect {
  const width = Math.max(rect.width, min);
  const height = Math.max(rect.height, min);
  return {
    left: rect.left - (width - rect.width) / 2,
    top: rect.top - (height - rect.height) / 2,
    width,
    height,
  };
}

/** The centre of each zone as a lat/lng, for callers building a route line.
 * Unchanged in shape from the react-native-maps version, so the Safe Route
 * screen did not have to change. */
export function zoneCentroids(twin: TwinVenue): Map<string, LatLng> {
  return new Map(
    twin.zones.map((zone) => {
      const [lon, lat] = zoneCentre(zone);
      return [zone.id, { latitude: lat, longitude: lon }];
    }),
  );
}

const styles = StyleSheet.create({
  container: { flex: 1, backgroundColor: C.bg, overflow: "hidden" },
  zone: {
    position: "absolute",
    borderRadius: 3,
    alignItems: "center",
    justifyContent: "center",
    paddingHorizontal: 2,
  },
  zoneLabel: { color: "#ffffffe6", fontSize: 10, fontWeight: "600", textAlign: "center" },
  // zIndex rather than document order: zones are drawn first and the route
  // must stay on top of them whatever the platform does with sibling painting.
  routeLeg: {
    position: "absolute",
    zIndex: 1,
    height: ROUTE_THICKNESS,
    borderRadius: ROUTE_THICKNESS / 2,
    backgroundColor: C.accent,
  },
  routeStop: {
    position: "absolute",
    zIndex: 2,
    width: 10,
    height: 10,
    borderRadius: 5,
    backgroundColor: C.accent,
  },
  routeStopStart: { width: 16, height: 16, borderRadius: 8, borderWidth: 3, borderColor: "#04140a" },
});
