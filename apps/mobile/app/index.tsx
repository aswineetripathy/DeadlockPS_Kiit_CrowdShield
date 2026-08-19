import { useCallback, useEffect, useRef, useState } from "react";
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
} from "react-native";
import MapView, { Polygon, type Region } from "react-native-maps";
import { api } from "../lib/api";
import { useMeshReporter } from "../lib/mesh";
import { levelOf, LEVEL_COLOR, LEVEL_LABEL } from "../lib/risk";
import type { TwinVenue, ZoneState } from "../lib/types";

const POLL_INTERVAL_MS = 2000;

function regionFromTwin(twin: TwinVenue): Region {
  let minLon = Infinity, maxLon = -Infinity, minLat = Infinity, maxLat = -Infinity;
  for (const z of twin.zones) {
    for (const [lon, lat] of z.polygon) {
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

export default function VenueMapScreen() {
  const [twin, setTwin] = useState<TwinVenue | null>(null);
  const [zones, setZones] = useState<Record<string, ZoneState>>({});
  const [error, setError] = useState<string | null>(null);
  const [selectedZoneId, setSelectedZoneId] = useState<string | null>(null);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);

  // Lane A, real door (PRD §5.2). This toggle is the Phase 3 minimum, not
  // the full first-launch consent screen — Phase 7 (§10.4) replaces it with
  // the proper "Contribute anonymous safety data / Alerts only" choice;
  // until then, sensing defaults off and a person opts in here.
  const [contributing, setContributing] = useState(false);
  const meshStatus = useMeshReporter(twin, contributing);

  useEffect(() => {
    api
      .getTwin()
      .then(setTwin)
      .catch((e) => setError(String(e)));
  }, []);

  const pollState = useCallback(() => {
    api
      .getState()
      .then((states) => {
        setZones(Object.fromEntries(states.map((s) => [s.zone_id, s])));
        setLastUpdated(new Date());
        setError(null);
      })
      .catch((e) => setError(String(e)));
  }, []);

  useEffect(() => {
    if (!twin) return;
    pollState();
    pollRef.current = setInterval(pollState, POLL_INTERVAL_MS);
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
    };
  }, [twin, pollState]);

  if (error && !twin) {
    return (
      <View style={styles.center}>
        <Text style={styles.errorText}>Could not reach CrowdShield Core.</Text>
        <Text style={styles.errorDetail}>{error}</Text>
      </View>
    );
  }
  if (!twin) {
    return (
      <View style={styles.center}>
        <ActivityIndicator color="#3ddc84" />
        <Text style={styles.loadingText}>Loading venue…</Text>
      </View>
    );
  }

  const selected = selectedZoneId ? twin.zones.find((z) => z.id === selectedZoneId) : null;
  const selectedState = selectedZoneId ? zones[selectedZoneId] : null;
  const totalOccupancy = Object.values(zones).reduce((s, z) => s + z.occupancy, 0);

  return (
    <View style={styles.flex}>
      <MapView style={styles.flex} initialRegion={regionFromTwin(twin)}>
        {twin.zones.map((zone) => {
          const level = levelOf(zones[zone.id]);
          const isSelected = zone.id === selectedZoneId;
          return (
            <Polygon
              key={zone.id}
              coordinates={zone.polygon.map(([lon, lat]) => ({ latitude: lat, longitude: lon }))}
              fillColor={LEVEL_COLOR[level] + (isSelected ? "cc" : "8c")}
              strokeColor={isSelected ? "#ffffff" : "#e8edf2aa"}
              strokeWidth={isSelected ? 2 : 1}
              tappable
              onPress={() => setSelectedZoneId(zone.id)}
            />
          );
        })}
      </MapView>

      <View style={styles.topBar}>
        <Text style={styles.venueName}>{twin.name}</Text>
        <Text style={styles.statusLine}>
          {lastUpdated ? `● Live · ${totalOccupancy.toLocaleString()} people` : "Connecting…"}
        </Text>
      </View>

      <ScrollView horizontal style={styles.legend} showsHorizontalScrollIndicator={false}>
        {(Object.keys(LEVEL_LABEL) as (keyof typeof LEVEL_LABEL)[]).map((level) => (
          <View key={level} style={styles.legendItem}>
            <View style={[styles.legendDot, { backgroundColor: LEVEL_COLOR[level] }]} />
            <Text style={styles.legendText}>{LEVEL_LABEL[level]}</Text>
          </View>
        ))}
      </ScrollView>

      <Pressable style={styles.meshToggle} onPress={() => setContributing((c) => !c)}>
        <View style={[styles.meshDot, { backgroundColor: contributing ? "#3ddc84" : "#ffffff44" }]} />
        <Text style={styles.meshText}>
          {contributing
            ? meshStatus.error
              ? meshStatus.error
              : `Contributing · ${meshStatus.zoneId ?? "locating…"}${meshStatus.motionState ? ` · ${meshStatus.motionState}` : ""}`
            : "Contribute anonymous safety data"}
        </Text>
      </Pressable>

      {selected && (
        <Pressable style={styles.detailCard} onPress={() => setSelectedZoneId(null)}>
          <Text style={styles.detailTitle}>{selected.name}</Text>
          <Text style={styles.detailSubtitle}>{selected.id}</Text>
          <View style={styles.detailRow}>
            <Text style={[styles.detailMetric, { color: LEVEL_COLOR[levelOf(selectedState)] }]}>
              CRS {Math.round(selectedState?.crs ?? 0)}
            </Text>
            <Text style={styles.detailMetric}>{(selectedState?.density ?? 0).toFixed(2)} p/m²</Text>
            <Text style={styles.detailMetric}>{selectedState?.occupancy ?? 0} people</Text>
          </View>
          <Text style={styles.detailHint}>{LEVEL_LABEL[levelOf(selectedState)]} · tap to dismiss</Text>
        </Pressable>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  center: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: "#0b1016",
    gap: 8,
  },
  loadingText: { color: "#ffffff88", marginTop: 8 },
  errorText: { color: "#eb5757", fontWeight: "600", fontSize: 16 },
  errorDetail: { color: "#ffffff66", marginTop: 4, textAlign: "center", paddingHorizontal: 24 },
  topBar: {
    position: "absolute",
    top: 12,
    left: 12,
    right: 12,
    backgroundColor: "#0e141bdd",
    borderRadius: 10,
    paddingVertical: 8,
    paddingHorizontal: 12,
  },
  venueName: { color: "#ffffff", fontWeight: "600", fontSize: 14 },
  statusLine: { color: "#3ddc84", fontSize: 12, marginTop: 2 },
  legend: {
    position: "absolute",
    bottom: 12,
    left: 12,
    right: 12,
  },
  legendItem: {
    flexDirection: "row",
    alignItems: "center",
    backgroundColor: "#0e141bdd",
    borderRadius: 8,
    paddingVertical: 6,
    paddingHorizontal: 10,
    marginRight: 8,
  },
  legendDot: { width: 8, height: 8, borderRadius: 4, marginRight: 6 },
  legendText: { color: "#ffffffcc", fontSize: 11 },
  meshToggle: {
    position: "absolute",
    bottom: 52,
    left: 12,
    flexDirection: "row",
    alignItems: "center",
    backgroundColor: "#0e141bdd",
    borderRadius: 8,
    paddingVertical: 6,
    paddingHorizontal: 10,
    alignSelf: "flex-start",
  },
  meshDot: { width: 8, height: 8, borderRadius: 4, marginRight: 6 },
  meshText: { color: "#ffffffcc", fontSize: 11 },
  detailCard: {
    position: "absolute",
    top: 64,
    left: 12,
    right: 12,
    backgroundColor: "#0e141bf0",
    borderRadius: 12,
    padding: 14,
  },
  detailTitle: { color: "#ffffff", fontWeight: "700", fontSize: 16 },
  detailSubtitle: { color: "#ffffff66", fontSize: 12, marginTop: 2 },
  detailRow: { flexDirection: "row", gap: 16, marginTop: 8 },
  detailMetric: { color: "#ffffffdd", fontFamily: "monospace", fontSize: 13 },
  detailHint: { color: "#ffffff44", fontSize: 10, marginTop: 8 },
});
