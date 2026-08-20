import { router } from "expo-router";
import { StyleSheet, Text, View } from "react-native";

import { useApp, useStaleness } from "../../lib/app-state";
import { LEVEL_COLOR } from "../../lib/risk";
import { Body, Button, C, Card, Empty, Heading, Screen, StalenessBanner } from "../../lib/ui";
import type { StringKey } from "../../lib/i18n";
import type { Alert, RiskLevel } from "../../lib/types";

const LEVEL_KEY: Record<RiskLevel, StringKey> = {
  green: "level.green",
  amber: "level.amber",
  orange: "level.orange",
  red: "level.red",
  critical: "level.critical",
};

/** PRD §10.1's Alerts, with its own constraint attached: *location-scoped so
 * people are not alarmed about zones they are nowhere near.*
 *
 * So this screen shows the alert on your zone first and largest, and anything
 * else only underneath, quietly, as context. An app that shows a stranger
 * every red zone in a 40,000-person venue teaches them to ignore it, and the
 * one that matters is the one it taught them to ignore.
 */
export default function AlertsScreen() {
  const { t, alerts, zoneId, twin, online } = useApp();
  const staleness = useStaleness();

  const mine = alerts.filter((a) => a.zone_id === zoneId);
  const elsewhere = alerts.filter((a) => a.zone_id !== zoneId);
  const nameOf = (id: string) => twin?.zones.find((z) => z.id === id)?.name ?? id;

  return (
    <Screen>
      <StalenessBanner offline={!online} text={online ? staleness : `${t("common.offline")} · ${staleness ?? ""}`} />

      {mine.length === 0 && elsewhere.length === 0 ? <Empty label={t("alerts.none")} /> : null}

      {mine.map((alert) => (
        <Card key={alert.id} style={[styles.mine, { borderColor: LEVEL_COLOR[alert.level] }]}>
          <Heading>{nameOf(alert.zone_id)}</Heading>
          <Text style={[styles.level, { color: LEVEL_COLOR[alert.level] }]}>{t(LEVEL_KEY[alert.level])}</Text>
          <Body>{t("notify.body", nameOf(alert.zone_id))}</Body>
          <Button
            label={t("home.safeExit")}
            tone="primary"
            onPress={() => router.push({ pathname: "/route", params: { from: alert.zone_id } })}
          />
        </Card>
      ))}

      {elsewhere.length > 0 ? (
        <View style={styles.elsewhere}>
          {elsewhere.map((alert: Alert) => (
            <View key={alert.id} style={styles.otherRow}>
              <View style={[styles.dot, { backgroundColor: LEVEL_COLOR[alert.level] }]} />
              <Text style={styles.otherText}>
                {nameOf(alert.zone_id)} · {t(LEVEL_KEY[alert.level])}
              </Text>
            </View>
          ))}
        </View>
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  mine: { borderWidth: 1, gap: 10 },
  level: { fontSize: 20, fontWeight: "700" },
  // Deliberately understated: this is context, not a warning aimed at you.
  elsewhere: { gap: 8, paddingTop: 4 },
  otherRow: { flexDirection: "row", alignItems: "center", gap: 10, paddingHorizontal: 4 },
  dot: { width: 8, height: 8, borderRadius: 4 },
  otherText: { color: C.faint, fontSize: 13 },
});
