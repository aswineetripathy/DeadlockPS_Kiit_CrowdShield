import { router } from "expo-router";
import { useState } from "react";
import { StyleSheet, Text, View } from "react-native";

import { useApp } from "../lib/app-state";
import { forgetEverything } from "../lib/db";
import { Body, Button, C, Card, Heading, Muted, Screen, Title } from "../lib/ui";

/** PRD §10.1's Privacy screen: "plain-language statement of exactly what is
 * collected; a single toggle to stop contributing sensing while keeping
 * alerts."
 *
 * The toggle is the same choice as the consent screen, reachable at any time,
 * and switching to "Alerts only" costs nothing — the phone keeps resolving its
 * own zone, so alerts, the map and the route out all keep working (lib/mesh.ts
 * splits exactly there). A privacy control that quietly degrades the safety
 * features is a threat, not a control.
 *
 * The delete button is here because DPDP's erasure right is not satisfied by
 * a policy paragraph. It clears everything this app has on this phone and
 * says so. What it cannot clear is what was already contributed — and it says
 * that too, because the honest answer is that those reports carry no identity
 * to erase by.
 */
export default function PrivacyScreen() {
  const { t, consent, setConsent } = useApp();
  const [forgotten, setForgotten] = useState(false);

  const contributing = consent === "contribute";

  async function forget() {
    await forgetEverything();
    setForgotten(true);
    // Back to the very start: with the consent record gone, `/` shows the
    // consent screen again, which is the correct state for a phone that has
    // told us to forget it.
    router.replace("/");
  }

  return (
    <Screen>
      <Title>{t("privacy.title")}</Title>
      <Body>{t("privacy.body")}</Body>

      <Card>
        <Heading>{t(contributing ? "privacy.contributing" : "privacy.alertsOnlyMode")}</Heading>
        <Button
          label={t(contributing ? "consent.alertsOnly" : "consent.contribute")}
          onPress={() => setConsent(contributing ? "alerts_only" : "contribute")}
        />
      </Card>

      {/* The five fields, named. A privacy statement that describes a category
          ("usage data") is not one anybody can check; this is the actual
          MeshReport, and it is the whole of it. */}
      <Card>
        <Muted>zone_id · motion_state · speed_bucket · ephemeral_id · ts</Muted>
        <View style={styles.rows}>
          <Text style={styles.no}>✗ name</Text>
          <Text style={styles.no}>✗ phone number</Text>
          <Text style={styles.no}>✗ exact position</Text>
          <Text style={styles.no}>✗ anything after the event</Text>
        </View>
      </Card>

      <Button label={forgotten ? t("privacy.forgotten") : t("privacy.forget")} tone="danger" onPress={forget} />
    </Screen>
  );
}

const styles = StyleSheet.create({
  rows: { gap: 6, marginTop: 4 },
  no: { color: C.faint, fontSize: 14 },
});
