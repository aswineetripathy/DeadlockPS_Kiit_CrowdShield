import { router } from "expo-router";
import { StyleSheet, Text, View } from "react-native";

import { useApp, useStaleness, useZoneState } from "../../lib/app-state";
import { LEVEL_COLOR } from "../../lib/risk";
import { Body, Button, C, Card, Heading, Muted, Screen, StalenessBanner } from "../../lib/ui";
import type { StringKey } from "../../lib/i18n";
import type { RiskLevel, ZoneState } from "../../lib/types";

const LEVEL_KEY: Record<RiskLevel, StringKey> = {
  green: "level.green",
  amber: "level.amber",
  orange: "level.orange",
  red: "level.red",
  critical: "level.critical",
};

/** How long it takes the people in front of you to clear, at the rate the
 * zone is actually clearing (PRD §10.1's "4 min wait at Gate 3").
 *
 * `throughflow` is persons per second leaving the zone, measured, so this is
 * a queue estimate rather than a guess — and it is deliberately **not** shown
 * when the zone is barely moving. A "wait" of 400 minutes is not information,
 * it is a number that makes an app look broken at the exact moment someone
 * needs to trust it. When flow is that low the level word ("Very crowded") is
 * the honest thing to show, and it is already on screen.
 */
function waitMinutes(state: ZoneState | null): number | null {
  if (!state || state.occupancy <= 0 || state.throughflow <= 0.05) return null;
  const minutes = state.occupancy / state.throughflow / 60;
  return minutes > 90 ? null : Math.max(1, Math.round(minutes));
}

export default function HomeScreen() {
  const { t, twin, zoneId, device, online, alerts } = useApp();
  const staleness = useStaleness();
  const state = useZoneState(zoneId);
  const zone = twin?.zones.find((z) => z.id === zoneId) ?? null;

  const level: RiskLevel = state?.level ?? "green";
  const wait = waitMinutes(state);
  const myAlert = alerts.find((a) => a.zone_id === zoneId) ?? null;

  return (
    <Screen>
      <StalenessBanner offline={!online} text={online ? staleness : `${t("common.offline")} · ${staleness ?? ""}`} />

      <Card style={[styles.hero, { borderColor: LEVEL_COLOR[level] }]}>
        <Muted>{t("home.yourZone")}</Muted>
        {zone ? (
          <>
            <Text style={styles.zoneName}>{zone.name}</Text>
            <Text style={[styles.levelWord, { color: LEVEL_COLOR[level] }]}>{t(LEVEL_KEY[level])}</Text>
            {wait !== null ? <Body>{t("home.wait", wait)}</Body> : null}
          </>
        ) : (
          <Text style={styles.zoneName}>
            {device.located ? t("home.outside") : t("home.locating")}
          </Text>
        )}
      </Card>

      {myAlert ? (
        <Card style={[styles.alertCard, { borderColor: LEVEL_COLOR[myAlert.level] }]}>
          <Heading>{t("notify.title")}</Heading>
          <Body>{t("notify.body", zone?.name ?? myAlert.zone_id)}</Body>
        </Card>
      ) : null}

      <Button
        label={t("home.safeExit")}
        tone="primary"
        onPress={() => router.push(zoneId ? { pathname: "/route", params: { from: zoneId } } : "/route")}
      />

      {state ? (
        <Card>
          <View style={styles.row}>
            <Metric label={t("common.people", state.occupancy.toLocaleString())} />
            <Metric label={`${state.density.toFixed(1)} p/m²`} />
          </View>
          {/* The zone's own numbers, shown small and last. A visitor does not
              need a Crush Risk Score; the word above is the answer. These are
              here because some people want to see the reading behind a claim,
              and hiding it would be the wrong instinct in a safety app. */}
        </Card>
      ) : null}
    </Screen>
  );
}

function Metric({ label }: { label: string }) {
  return <Text style={styles.metric}>{label}</Text>;
}

const styles = StyleSheet.create({
  hero: { borderWidth: 1, gap: 6 },
  zoneName: { color: C.text, fontSize: 26, fontWeight: "700" },
  levelWord: { fontSize: 20, fontWeight: "700" },
  alertCard: { borderWidth: 1 },
  row: { flexDirection: "row", gap: 18 },
  metric: { color: C.muted, fontSize: 14, fontVariant: ["tabular-nums"] },
});
