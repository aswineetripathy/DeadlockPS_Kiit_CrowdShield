// The venue drawn on a map, and the only module in the app that touches
// `react-native-maps`.
//
// Same rule as lib/notify.ts, for the same reason. `react-native-maps` reaches
// `TurboModuleRegistry.getEnforcing('RNMapsAirModule')` while its own module
// body evaluates (src/specs/NativeAirMapsModule.ts), and `getEnforcing`
// **throws** when the native module is absent — which it is in Expo Go, where
// third-party native modules are not part of the client binary. A static
// `import MapView from "react-native-maps"` in a screen therefore takes down
// the whole route group on launch, and expo-router reports it as a missing
// default export somewhere else entirely.
//
// So the import is type-only (erased), the runtime load is a guarded lazy
// `require`, and a runtime that cannot host it gets an honest notice instead
// of a crash. In a development or release build this is the real map, with
// every polygon and polyline PRD §10.1 asks for.
//
// Unifying the two map surfaces here is the other half of the point: the Map
// screen and the Safe Route screen were drawing the same zone polygons from
// two copies of the same code.

import { isRunningInExpoGo } from "expo";
import { StyleSheet, Text, View, type StyleProp, type ViewStyle } from "react-native";

import type * as ReactNativeMaps from "react-native-maps";

import { C } from "../lib/ui";
import { regionFromTwin } from "../lib/venue-map";
import type { TwinVenue } from "../lib/types";

//: `undefined` = not tried yet, `null` = deliberately unavailable.
let module_: typeof ReactNativeMaps | null | undefined;
let warned = false;

function maps(): typeof ReactNativeMaps | null {
  if (module_ !== undefined) return module_;
  if (isRunningInExpoGo()) {
    module_ = null;
    if (!warned) {
      warned = true;
      console.warn(
        "[CrowdShield] The map needs a development build: react-native-maps is a " +
          "third-party native module and is not in the Expo Go client. Every other " +
          "screen works here — see docs/COMPANION.md §5.",
      );
    }
    return null;
  }
  module_ = require("react-native-maps") as typeof ReactNativeMaps;
  return module_;
}

/** Whether this runtime can draw a map. Screens use it to show something
 * useful in place of the map rather than an empty rectangle. */
export function mapsAvailable(): boolean {
  return maps() !== null;
}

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

/** The venue's zones as tappable polygons, with an optional route over them. */
export function VenueMap({
  twin,
  fillColor,
  strokeColor,
  strokeWidth,
  onZonePress,
  polyline,
  style,
}: VenueMapProps) {
  const M = maps();
  if (!M) return <MapUnavailable style={style} />;

  const MapView = M.default;
  const { Polygon, Polyline } = M;

  return (
    <MapView style={[styles.fill, style]} initialRegion={regionFromTwin(twin)}>
      {twin.zones.map((zone) => (
        <Polygon
          key={zone.id}
          coordinates={zone.polygon.map(([lon, lat]) => ({ latitude: lat, longitude: lon }))}
          fillColor={fillColor(zone.id)}
          strokeColor={strokeColor?.(zone.id) ?? C.line}
          strokeWidth={strokeWidth?.(zone.id) ?? 1}
          tappable={onZonePress !== undefined}
          onPress={onZonePress ? () => onZonePress(zone.id) : undefined}
        />
      ))}
      {polyline && polyline.length > 1 ? (
        <Polyline coordinates={polyline} strokeColor={C.accent} strokeWidth={5} />
      ) : null}
    </MapView>
  );
}

/** Shown only in Expo Go, which is a development runtime and never shipped —
 * so this one string is not run through lib/i18n. It says what is missing and
 * what to do about it, rather than rendering an empty box that looks like a
 * bug in the map. */
function MapUnavailable({ style }: { style?: StyleProp<ViewStyle> }) {
  return (
    <View style={[styles.fill, styles.unavailable, style]}>
      <Text style={styles.glyph}>🗺</Text>
      <Text style={styles.title}>Map needs the development build</Text>
      <Text style={styles.body}>
        react-native-maps is not part of the Expo Go client. Everything else on this screen is live.
      </Text>
    </View>
  );
}

/** The centroid of each zone, for drawing a route between them. Here rather
 * than in a screen because it is map geometry and the Route screen was the
 * only caller. */
export function zoneCentroids(twin: TwinVenue): Map<string, LatLng> {
  return new Map(
    twin.zones.map((zone) => {
      const ring = zone.polygon;
      return [
        zone.id,
        {
          latitude: ring.reduce((sum, [, y]) => sum + y, 0) / ring.length,
          longitude: ring.reduce((sum, [x]) => sum + x, 0) / ring.length,
        },
      ];
    }),
  );
}

const styles = StyleSheet.create({
  fill: { flex: 1 },
  unavailable: {
    alignItems: "center",
    justifyContent: "center",
    gap: 8,
    padding: 24,
    backgroundColor: C.card,
    borderRadius: 12,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
  },
  glyph: { fontSize: 34 },
  title: { color: C.text, fontSize: 16, fontWeight: "700", textAlign: "center" },
  body: { color: C.muted, fontSize: 13, textAlign: "center", lineHeight: 19 },
});
