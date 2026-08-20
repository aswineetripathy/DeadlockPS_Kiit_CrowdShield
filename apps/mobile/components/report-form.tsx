import * as ImagePicker from "expo-image-picker";
import { useState } from "react";
import { Image, Pressable, StyleSheet, Text, TextInput, View } from "react-native";

import { api } from "../lib/api";
import { useApp } from "../lib/app-state";
import { queueReport } from "../lib/db";
import { Body, Button, C, Card, Heading, Muted, Screen } from "../lib/ui";
import type { StringKey } from "../lib/i18n";
import type { IncidentCategory } from "../lib/types";

const CATEGORIES: { id: IncidentCategory; key: StringKey; glyph: string }[] = [
  { id: "crowd_surge", key: "cat.crowd_surge", glyph: "👥" },
  { id: "medical", key: "cat.medical", glyph: "✚" },
  { id: "barricade", key: "cat.barricade", glyph: "⛔" },
  { id: "lost_person", key: "cat.lost_person", glyph: "🧭" },
  { id: "other", key: "cat.other", glyph: "…" },
];

/** PRD §10.1's Report, and §10.2's Escalate — the same form, used by both.
 *
 * A marshal's report is not a different *screen*, it is the same act with a
 * different `reported_by_role`, which the incident store weights above a
 * citizen's. Building it twice would have meant two places to get the zone
 * tagging wrong.
 *
 * "One tap → category → optional photo/voice note → auto zone-tagged, no
 * manual location entry."
 *
 * Two details carry most of the weight:
 *
 * **The zone is not a form field.** It comes from the phone's own resolved
 * zone. Someone in a crush is not going to scroll a picker of fourteen zone
 * names, and the reports that matter most are filed by the people least able
 * to fill in a form.
 *
 * **A report is never lost.** With no connectivity it goes to SQLite and
 * flushes on the next successful poll (lib/app-state.tsx). The button says
 * which of the two happened, because "Sent" when nothing was sent is the kind
 * of lie that gets someone hurt.
 */
export function ReportForm() {
  const { t, zoneId, twin, lang, role, refreshQueue } = useApp();
  const [category, setCategory] = useState<IncidentCategory | null>(null);
  const [text, setText] = useState("");
  const [photoUri, setPhotoUri] = useState<string | null>(null);
  const [outcome, setOutcome] = useState<"sent" | "queued" | null>(null);
  const [sending, setSending] = useState(false);

  const zoneName = twin?.zones.find((z) => z.id === zoneId)?.name ?? null;

  async function addPhoto() {
    const permission = await ImagePicker.requestCameraPermissionsAsync();
    if (!permission.granted) return;
    const result = await ImagePicker.launchCameraAsync({ mediaTypes: ["images"], quality: 0.5 });
    if (!result.canceled && result.assets[0]) setPhotoUri(result.assets[0].uri);
  }

  async function send() {
    if (!category || !zoneId) return;
    setSending(true);
    const body = {
      zone_id: zoneId,
      category,
      reported_by_role: role === "marshal" ? ("marshal" as const) : ("citizen" as const),
      raw_text: text.trim(),
      lang,
    };
    try {
      await api.postIncident(body);
      setOutcome("sent");
    } catch {
      // The photo stays on the phone. PRD §5's privacy gate takes structured
      // observations, not images, and there is no endpoint that accepts one —
      // so the URI is queued as a local reference rather than pretending it
      // will be uploaded.
      await queueReport(body, photoUri);
      setOutcome("queued");
      refreshQueue();
    } finally {
      setSending(false);
      setCategory(null);
      setText("");
      setPhotoUri(null);
    }
  }

  if (outcome) {
    return (
      <Screen>
        <Card>
          <Heading>{t(outcome === "sent" ? "report.sent" : "report.queued")}</Heading>
          <Button label={t("report.title")} onPress={() => setOutcome(null)} />
        </Card>
      </Screen>
    );
  }

  return (
    <Screen>
      <Card>
        <Heading>{t("report.category")}</Heading>
        <View style={styles.grid}>
          {CATEGORIES.map((option) => {
            const selected = option.id === category;
            return (
              <Pressable
                key={option.id}
                accessibilityRole="button"
                accessibilityState={{ selected }}
                onPress={() => setCategory(option.id)}
                style={[styles.tile, selected && styles.tileOn]}
              >
                <Text style={styles.glyph}>{option.glyph}</Text>
                <Text style={[styles.tileText, selected && styles.tileTextOn]}>{t(option.key)}</Text>
              </Pressable>
            );
          })}
        </View>
      </Card>

      <Card>
        {/* Auto zone-tagged, and shown so the person can see what is attached
            to their report rather than being asked to supply it. */}
        <Muted>{zoneName ? `${t("home.yourZone")}: ${zoneName}` : t("home.locating")}</Muted>
        <TextInput
          style={styles.input}
          placeholder={t("report.describe")}
          placeholderTextColor={C.faint}
          value={text}
          onChangeText={setText}
          multiline
          maxLength={280}
        />
        {photoUri ? <Image source={{ uri: photoUri }} style={styles.photo} /> : null}
        <Button label={t("report.photo")} onPress={addPhoto} />
      </Card>

      <Button
        label={t("report.send")}
        tone="primary"
        disabled={!category || !zoneId || sending}
        onPress={send}
      />
      {!zoneId ? <Body>{t("home.outside")}</Body> : null}
    </Screen>
  );
}

const styles = StyleSheet.create({
  grid: { flexDirection: "row", flexWrap: "wrap", gap: 10 },
  tile: {
    width: "47%",
    backgroundColor: C.cardRaised,
    borderRadius: 12,
    borderWidth: 1,
    borderColor: C.line,
    paddingVertical: 18,
    alignItems: "center",
    gap: 6,
  },
  tileOn: { borderColor: C.accent, backgroundColor: "#14261c" },
  glyph: { fontSize: 26 },
  tileText: { color: C.muted, fontSize: 14, fontWeight: "600", textAlign: "center" },
  tileTextOn: { color: C.text },
  input: {
    backgroundColor: C.cardRaised,
    borderRadius: 10,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
    color: C.text,
    padding: 12,
    minHeight: 72,
    fontSize: 15,
    textAlignVertical: "top",
  },
  photo: { width: "100%", height: 160, borderRadius: 10 },
});
