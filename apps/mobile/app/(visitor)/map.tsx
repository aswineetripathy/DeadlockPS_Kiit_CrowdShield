import { useState } from "react";
import { Pressable, ScrollView, StyleSheet, Text, View } from "react-native";

import { VenueMap, mapsAvailable } from "../../components/venue-map";
import { useApp, useStaleness } from "../../lib/app-state";
import { LEVEL_COLOR } from "../../lib/risk";
import { C } from "../../lib/ui";
import type { StringKey } from "../../lib/i18n";
import type { RiskLevel } from "../../lib/types";

const LEVEL_KEY: Record<RiskLevel, StringKey> = {
  green: "level.green",
  amber: "level.amber",
  orange: "level.orange",
  red: "level.red",
  critical: "level.critical",
};
const LEVELS = Object.keys(LEVEL_KEY) as RiskLevel[];

/** PRD §10.1's Map: the venue, risk-coloured, with your own zone marked.
 *
 * Renders from the cached twin, so it draws with no network — §10.3's first
 * promise. The colours come from `zones`, which is cached too; when they are
 * stale the banner says so rather than the map quietly showing an old venue
 * as though it were now.
 */
export default function MapScreen() {
  const { t, twin, zones, zoneId, online } = useApp();
  const staleness = useStaleness();
  const [selectedId, setSelectedId] = useState<string | null>(null);

  if (!twin) {
    return (
      <View style={styles.centre}>
        <Text style={styles.muted}>{t("home.locating")}</Text>
      </View>
    );
  }

  const selected = selectedId ? twin.zones.find((z) => z.id === selectedId) : null;
  const selectedState = selectedId ? zones[selectedId] : null;
  const occupancy = Object.values(zones).reduce((sum, z) => sum + z.occupancy, 0);

  return (
    <View style={styles.flex}>
      <VenueMap
        twin={twin}
        fillColor={(id) => LEVEL_COLOR[zones[id]?.level ?? "green"] + (id === selectedId ? "cc" : "8c")}
        // Your own zone keeps a white outline whatever its colour, so
        // "where am I" never depends on reading a shade.
        strokeColor={(id) => (id === zoneId ? "#ffffff" : id === selectedId ? "#ffffffcc" : "#e8edf2aa")}
        strokeWidth={(id) => (id === zoneId ? 3 : id === selectedId ? 2 : 1)}
        onZonePress={setSelectedId}
      />

      {/* Where the map cannot draw (Expo Go), the same information as a list —
          not a stand-in for the map, just the zones and their levels, which is
          what the colours were carrying. Tapping one opens the same card. */}
      {!mapsAvailable() ? (
        <ScrollView style={styles.zoneList} contentContainerStyle={styles.zoneListBody}>
          {twin.zones.map((zone) => {
            const level = zones[zone.id]?.level ?? "green";
            return (
              <Pressable key={zone.id} style={styles.zoneRow} onPress={() => setSelectedId(zone.id)}>
                <View style={[styles.zoneDot, { backgroundColor: LEVEL_COLOR[level] }]} />
                <Text style={styles.zoneRowName}>{zone.name}</Text>
                <Text style={styles.zoneRowLevel}>{t(LEVEL_KEY[level])}</Text>
              </Pressable>
            );
          })}
        </ScrollView>
      ) : null}

      <View style={styles.topBar}>
        <Text style={styles.venueName}>{twin.name}</Text>
        <Text style={[styles.statusLine, { color: online ? C.accent : C.warn }]}>
          {online ? `● ${occupancy.toLocaleString()}` : `○ ${t("common.offline")}`}
          {staleness ? ` · ${staleness}` : ""}
        </Text>
      </View>

      <ScrollView horizontal style={styles.legend} showsHorizontalScrollIndicator={false}>
        {LEVELS.map((level) => (
          <View key={level} style={styles.legendItem}>
            <View style={[styles.legendDot, { backgroundColor: LEVEL_COLOR[level] }]} />
            <Text style={styles.legendText}>{t(LEVEL_KEY[level])}</Text>
          </View>
        ))}
      </ScrollView>

      {selected && (
        <Pressable style={styles.detailCard} onPress={() => setSelectedId(null)}>
          <Text style={styles.detailTitle}>{selected.name}</Text>
          <Text style={[styles.detailLevel, { color: LEVEL_COLOR[selectedState?.level ?? "green"] }]}>
            {t(LEVEL_KEY[selectedState?.level ?? "green"])}
          </Text>
          <Text style={styles.detailMetrics}>
            {t("common.people", (selectedState?.occupancy ?? 0).toLocaleString())} ·{" "}
            {(selectedState?.density ?? 0).toFixed(1)} p/m²
          </Text>
        </Pressable>
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1 },
  centre: { flex: 1, alignItems: "center", justifyContent: "center", backgroundColor: C.bg },
  muted: { color: C.muted },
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
  venueName: { color: C.text, fontWeight: "600", fontSize: 14 },
  statusLine: { fontSize: 12, marginTop: 2 },
  legend: { position: "absolute", bottom: 12, left: 12, right: 12 },
  zoneList: { position: "absolute", top: 200, left: 12, right: 12, bottom: 56 },
  zoneListBody: { gap: 6, paddingBottom: 8 },
  zoneRow: {
    flexDirection: "row",
    alignItems: "center",
    gap: 10,
    backgroundColor: "#0e141bee",
    borderRadius: 10,
    paddingVertical: 11,
    paddingHorizontal: 12,
  },
  zoneDot: { width: 9, height: 9, borderRadius: 5 },
  zoneRowName: { color: C.text, fontSize: 15, flex: 1 },
  zoneRowLevel: { color: C.muted, fontSize: 13 },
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
  detailCard: {
    position: "absolute",
    top: 64,
    left: 12,
    right: 12,
    backgroundColor: "#0e141bf0",
    borderRadius: 12,
    padding: 14,
    gap: 4,
  },
  detailTitle: { color: C.text, fontWeight: "700", fontSize: 17 },
  detailLevel: { fontSize: 15, fontWeight: "700" },
  detailMetrics: { color: C.muted, fontSize: 13, fontVariant: ["tabular-nums"] },
});
