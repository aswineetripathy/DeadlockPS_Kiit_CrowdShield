import { useCallback, useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { api } from "../../lib/api";
import { useApp } from "../../lib/app-state";
import { LEVEL_COLOR } from "../../lib/risk";
import { C, Card, Empty, Muted, Screen } from "../../lib/ui";
import type { Marshal } from "../../lib/types";

/** PRD §10.2's Roster — "where other marshals are, so coverage gaps are
 * visible."
 *
 * Grouped by zone rather than listed by person, because the question a
 * marshal is actually asking is about *places*: which zones have somebody and
 * which do not. A flat list of names sorted alphabetically answers a question
 * nobody has.
 *
 * The gap list at the bottom is the point of the screen. It shows zones that
 * are Orange or worse with nobody reporting in from them — which is the one
 * thing a roster can tell you that a map cannot.
 */
export default function RosterScreen() {
  const { t, twin, zones, marshalId } = useApp();
  const [roster, setRoster] = useState<Marshal[]>([]);

  const load = useCallback(async () => {
    try {
      setRoster(await api.getRoster());
    } catch {
      // Presence is a nicety. Keep the last known roster rather than blanking
      // it, which would read as "everybody left".
    }
  }, []);

  useEffect(() => {
    load();
    const timer = setInterval(load, 10_000);
    return () => clearInterval(timer);
  }, [load]);

  const nameOf = (id: string) => twin?.zones.find((z) => z.id === id)?.name ?? id;
  const covered = new Set(roster.map((m) => m.zone_id).filter((id): id is string => id !== null));
  const byZone = new Map<string, Marshal[]>();
  for (const marshal of roster) {
    const key = marshal.zone_id ?? "";
    byZone.set(key, [...(byZone.get(key) ?? []), marshal]);
  }

  const gaps = Object.values(zones).filter(
    (zone) => !covered.has(zone.zone_id) && (zone.level === "orange" || zone.level === "red" || zone.level === "critical"),
  );

  return (
    <Screen>
      {roster.length === 0 ? <Empty label={t("roster.none")} /> : null}

      {[...byZone.entries()].map(([zoneId, marshals]) => (
        <Card key={zoneId || "unplaced"}>
          <View style={styles.zoneHeader}>
            <View
              style={[styles.dot, { backgroundColor: LEVEL_COLOR[zones[zoneId]?.level ?? "green"] }]}
            />
            <Text style={styles.zoneName}>{zoneId ? nameOf(zoneId) : "—"}</Text>
          </View>
          {marshals.map((marshal) => (
            <Text key={marshal.id} style={styles.marshal}>
              {marshal.id === marshalId ? "▸ " : "  "}
              {marshal.name || marshal.id}
              {marshal.open_tasks > 0 ? `  ·  ${marshal.open_tasks}` : ""}
            </Text>
          ))}
        </Card>
      ))}

      {gaps.length > 0 ? (
        <Card style={styles.gaps}>
          <Muted>{t("roster.gaps")}</Muted>
          {gaps.map((zone) => (
            <View key={zone.zone_id} style={styles.zoneHeader}>
              <View style={[styles.dot, { backgroundColor: LEVEL_COLOR[zone.level] }]} />
              <Text style={styles.gapName}>{nameOf(zone.zone_id)}</Text>
            </View>
          ))}
        </Card>
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  zoneHeader: { flexDirection: "row", alignItems: "center", gap: 9 },
  dot: { width: 9, height: 9, borderRadius: 5 },
  zoneName: { color: C.text, fontSize: 16, fontWeight: "600" },
  marshal: { color: C.muted, fontSize: 14, fontVariant: ["tabular-nums"] },
  gaps: { borderWidth: 1, borderColor: C.danger },
  gapName: { color: C.danger, fontSize: 15, fontWeight: "600" },
});
