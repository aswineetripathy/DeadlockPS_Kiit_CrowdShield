import { router } from "expo-router";
import { useCallback, useEffect, useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { api } from "../../lib/api";
import { useApp } from "../../lib/app-state";
import { LEVEL_COLOR } from "../../lib/risk";
import { Body, Button, C, Card, Empty, Heading, LevelPill, Loading, Muted, Screen } from "../../lib/ui";
import type { StringKey } from "../../lib/i18n";
import type { RiskLevel, ZoneBrief } from "../../lib/types";

const LEVEL_KEY: Record<RiskLevel, StringKey> = {
  green: "level.green",
  amber: "level.amber",
  orange: "level.orange",
  red: "level.red",
  critical: "level.critical",
};

/** PRD §10.2's Zone Brief — "3,000 people will reach you in 6 minutes".
 *
 * The upstream headline is the top of the screen and the zone's own numbers
 * are below it, which is the opposite of every dashboard and is the point: a
 * marshal standing in a zone can see how full it is. What they cannot see is
 * the crowd two zones back that is about to arrive, and that is the number
 * that decides whether they move the barricade now or in five minutes.
 *
 * The headline sentence is composed server-side (app/marshals.py) rather than
 * here, so the phone and the portal quote the same words — the same reason
 * `InterventionAction.label` exists.
 */
export default function BriefScreen() {
  const { t, zoneId, twin, online } = useApp();
  const [brief, setBrief] = useState<ZoneBrief | null>(null);

  const load = useCallback(async () => {
    if (!zoneId) return;
    try {
      setBrief(await api.getZoneBrief(zoneId));
    } catch {
      // Keep the last brief on screen; it is still roughly true.
    }
  }, [zoneId]);

  useEffect(() => {
    load();
    const timer = setInterval(load, 5000);
    return () => clearInterval(timer);
  }, [load]);

  // Two different "not yet": no zone resolved, versus a zone with no brief
  // back. Showing the same words for both makes a working app look stuck.
  if (!zoneId) return <Screen><Empty label={t("home.locating")} /></Screen>;
  if (!brief) return <Screen><Loading /></Screen>;

  const level = brief.state.level;

  return (
    <Screen>
      {!online ? <Muted>{t("common.offline")}</Muted> : null}

      <Card style={styles.hero}>
        <Muted>{brief.zone_name}</Muted>
        {brief.upstream_people > 0 ? (
          <>
            <Text style={styles.headline}>{t("brief.upstream", brief.upstream_people.toLocaleString())}</Text>
            {brief.upstream_eta_min !== null ? (
              <Text style={styles.eta}>{t("brief.eta", brief.upstream_eta_min)}</Text>
            ) : null}
          </>
        ) : (
          <Body>{t("brief.nothing")}</Body>
        )}
      </Card>

      {brief.sources.map((source) => (
        <View key={source.zone_id} style={styles.sourceRow}>
          <View style={[styles.dot, { backgroundColor: LEVEL_COLOR[source.level] }]} />
          <Text style={styles.sourceName}>{source.zone_name}</Text>
          <Text style={styles.sourceNumbers}>
            {source.occupancy.toLocaleString()} · {source.eta_min} min
          </Text>
        </View>
      ))}

      <Card>
        <Heading>{brief.zone_name}</Heading>
        <LevelPill level={level} label={t(LEVEL_KEY[level])} />
        <Text style={styles.metrics}>
          {t("common.people", brief.state.occupancy.toLocaleString())} · {brief.state.density.toFixed(1)} p/m² ·
          CRS {Math.round(brief.state.crs)}
        </Text>
      </Card>

      {/* PRD §10.2's Escalate, where a marshal actually is when they need it. */}
      <Button
        label={t("report.title")}
        tone="danger"
        onPress={() => router.push("/escalate")}
      />
      {twin ? <Muted>{twin.name}</Muted> : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  hero: { gap: 6 },
  headline: { color: C.text, fontSize: 26, fontWeight: "700", lineHeight: 32 },
  eta: { color: C.warn, fontSize: 20, fontWeight: "700" },
  sourceRow: { flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 6 },
  dot: { width: 9, height: 9, borderRadius: 5 },
  sourceName: { color: C.text, fontSize: 15, flex: 1 },
  sourceNumbers: { color: C.muted, fontSize: 13, fontVariant: ["tabular-nums"] },
  metrics: { color: C.muted, fontSize: 14, fontVariant: ["tabular-nums"] },
});
