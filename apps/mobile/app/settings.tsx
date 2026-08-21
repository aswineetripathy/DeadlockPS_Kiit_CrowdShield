import { router } from "expo-router";
import { useState } from "react";
import { Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { useApp } from "../lib/app-state";
import { LANGUAGES, LANGUAGE_NAMES } from "../lib/i18n";
import type { Lang } from "../lib/i18n";
import { Button, C, Card, Heading, Muted, Screen } from "../lib/ui";

/** PRD §10's "role is chosen at first launch and switchable in settings", plus
 * §7.8's language switcher. Everything here is one tap and takes effect
 * immediately — no save button, because a settings screen with an unsaved
 * state is a settings screen people get wrong. */
export default function SettingsScreen() {
  const { t, lang, setLang, role, setRole, marshalId, marshalName, setMarshalIdentity,
    twin, zoneId, simulatedZoneId, setSimulatedZoneId } = useApp();
  const [name, setName] = useState(marshalName);

  async function switchRole(next: "visitor" | "marshal") {
    await setRole(next);
    router.replace(next === "marshal" ? "/tasks" : "/home");
  }

  return (
    <Screen>
      <Card>
        <Heading>{t("common.language")}</Heading>
        <View style={styles.chips}>
          {LANGUAGES.map((code: Lang) => (
            <Pressable
              key={code}
              accessibilityRole="button"
              accessibilityState={{ selected: code === lang }}
              onPress={() => setLang(code)}
              style={[styles.chip, code === lang && styles.chipOn]}
            >
              <Text style={[styles.chipText, code === lang && styles.chipTextOn]}>{LANGUAGE_NAMES[code]}</Text>
            </Pressable>
          ))}
        </View>
      </Card>

      <Card>
        <Heading>{t("common.role")}</Heading>
        <View style={styles.chips}>
          {(["visitor", "marshal"] as const).map((option) => (
            <Pressable
              key={option}
              accessibilityRole="button"
              accessibilityState={{ selected: option === role }}
              onPress={() => switchRole(option)}
              style={[styles.chip, option === role && styles.chipOn]}
            >
              <Text style={[styles.chipText, option === role && styles.chipTextOn]}>
                {t(option === "marshal" ? "role.marshal" : "role.visitor")}
              </Text>
            </Pressable>
          ))}
        </View>

        {role === "marshal" ? (
          <>
            {/* A marshal is identified — see apps/api/app/marshals.py for why
                that is the one exception in this system. The id is issued by
                the install; the name is what other marshals see on the roster. */}
            <Muted>{marshalId}</Muted>
            <TextInput
              style={styles.input}
              value={name}
              onChangeText={setName}
              onBlur={() => setMarshalIdentity(marshalId, name.trim())}
              placeholder="Name"
              placeholderTextColor={C.faint}
              autoCapitalize="words"
            />
          </>
        ) : null}
      </Card>

      <Button label={t("privacy.title")} onPress={() => router.push("/privacy")} />

      {/* Development only — `__DEV__` is false in a release build, so this
          whole block compiles away and the stored value is ignored. The venue
          is a real place with real coordinates; a phone anywhere else is
          correctly told it is outside, which is useless when the thing you are
          testing is the app. Not translated: it is never shipped. */}
      {__DEV__ ? (
        <Card>
          <Heading>Simulate your zone</Heading>
          <Muted>
            Development only. The venue is at 20.30°N, 85.84°E — pick a zone to test from anywhere.
          </Muted>
          <View style={styles.chips}>
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ selected: simulatedZoneId === null }}
              onPress={() => setSimulatedZoneId(null)}
              style={[styles.chip, simulatedZoneId === null && styles.chipOn]}
            >
              <Text style={[styles.chipText, simulatedZoneId === null && styles.chipTextOn]}>
                Real GPS{zoneId && simulatedZoneId === null ? ` · ${zoneId}` : ""}
              </Text>
            </Pressable>
            {(twin?.zones ?? []).map((zone) => (
              <Pressable
                key={zone.id}
                accessibilityRole="button"
                accessibilityState={{ selected: zone.id === simulatedZoneId }}
                onPress={() => setSimulatedZoneId(zone.id)}
                style={[styles.chip, zone.id === simulatedZoneId && styles.chipOn]}
              >
                <Text style={[styles.chipText, zone.id === simulatedZoneId && styles.chipTextOn]}>
                  {zone.id} {zone.name}
                </Text>
              </Pressable>
            ))}
          </View>
        </Card>
      ) : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  chips: { flexDirection: "row", flexWrap: "wrap", gap: 8 },
  chip: {
    paddingVertical: 9,
    paddingHorizontal: 14,
    borderRadius: 999,
    backgroundColor: C.cardRaised,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
  },
  chipOn: { borderColor: C.accent, backgroundColor: "#14261c" },
  chipText: { color: C.muted, fontSize: 14 },
  chipTextOn: { color: C.text, fontWeight: "600" },
  input: {
    backgroundColor: C.cardRaised,
    borderRadius: 10,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
    color: C.text,
    padding: 12,
    fontSize: 15,
  },
});
