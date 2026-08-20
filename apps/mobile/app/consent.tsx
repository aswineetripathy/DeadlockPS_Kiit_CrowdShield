import { router } from "expo-router";
import { Pressable, StyleSheet, Text, View } from "react-native";

import { useApp } from "../lib/app-state";
import { LANGUAGES, LANGUAGE_NAMES } from "../lib/i18n";
import type { Lang } from "../lib/i18n";
import { Body, C, Screen, Title } from "../lib/ui";

/** PRD §10.4, done the way §10.4 asks for it.
 *
 * Both buttons are the same size, the same weight, and the same colour. That
 * is the whole design requirement and it is the one most consent screens
 * break: the "yes" is a filled primary and the "no" is grey eight-point text,
 * and the resulting consent is not freely given. Here, "Alerts only" is a
 * fully functional mode — the phone still works out its own zone, still shows
 * the map, still routes you out, still warns you (see lib/mesh.ts's two
 * hooks) — and the screen is allowed to say so plainly because it is true.
 *
 * The language switcher is *on this screen*, above the choice. Someone who
 * cannot read the consent notice has not consented to anything.
 */
export default function ConsentScreen() {
  const { t, lang, setLang, setRole, setConsent, role } = useApp();

  async function choose(consented: "contribute" | "alerts_only") {
    // Persisted before navigating: the gate at `/` reads this back, and a
    // race there would bounce the person straight to this screen again.
    await setConsent(consented);
    router.replace(role === "marshal" ? "/tasks" : "/home");
  }

  return (
    <Screen style={styles.body}>
      <View style={styles.languages}>
        {LANGUAGES.map((code: Lang) => (
          <Pressable
            key={code}
            accessibilityRole="button"
            onPress={() => setLang(code)}
            style={[styles.langChip, code === lang && styles.langChipOn]}
          >
            <Text style={[styles.langText, code === lang && styles.langTextOn]}>{LANGUAGE_NAMES[code]}</Text>
          </Pressable>
        ))}
      </View>

      <View style={styles.spacer} />

      <Title>{t("consent.title")}</Title>
      <Body>{t("consent.body")}</Body>

      <View style={styles.spacer} />

      <View style={styles.choices}>
        <Pressable
          accessibilityRole="button"
          style={({ pressed }) => [styles.choice, pressed && styles.choicePressed]}
          onPress={() => choose("contribute")}
        >
          <Text style={styles.choiceText}>{t("consent.contribute")}</Text>
        </Pressable>
        <Pressable
          accessibilityRole="button"
          style={({ pressed }) => [styles.choice, pressed && styles.choicePressed]}
          onPress={() => choose("alerts_only")}
        >
          <Text style={styles.choiceText}>{t("consent.alertsOnly")}</Text>
        </Pressable>
      </View>

      <Pressable
        accessibilityRole="button"
        onPress={() => setRole(role === "marshal" ? "visitor" : "marshal")}
        style={styles.roleRow}
      >
        <Text style={styles.roleText}>
          {t("common.role")}: {t(role === "marshal" ? "role.marshal" : "role.visitor")}
        </Text>
      </Pressable>
    </Screen>
  );
}

const styles = StyleSheet.create({
  body: { flexGrow: 1, justifyContent: "center", gap: 14 },
  spacer: { height: 8 },
  languages: { flexDirection: "row", flexWrap: "wrap", gap: 8, justifyContent: "center" },
  langChip: {
    paddingVertical: 7,
    paddingHorizontal: 12,
    borderRadius: 999,
    backgroundColor: C.card,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
  },
  langChipOn: { backgroundColor: C.cardRaised, borderColor: C.accent },
  langText: { color: C.muted, fontSize: 14 },
  langTextOn: { color: C.text, fontWeight: "600" },

  // Identical styling for both. See the docstring — this is the requirement.
  choices: { gap: 12 },
  choice: {
    backgroundColor: C.cardRaised,
    borderWidth: 1,
    borderColor: C.line,
    borderRadius: 12,
    paddingVertical: 18,
    alignItems: "center",
  },
  choicePressed: { opacity: 0.75 },
  choiceText: { color: C.text, fontSize: 16, fontWeight: "600", textAlign: "center" },

  roleRow: { alignItems: "center", paddingVertical: 12 },
  roleText: { color: C.faint, fontSize: 13 },
});
