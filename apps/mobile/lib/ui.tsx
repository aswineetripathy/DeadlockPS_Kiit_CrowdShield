// The Companion's small design system.
//
// Not a component library — a dozen screens sharing one palette, one card,
// one button and one banner, so that "what does Orange look like" has exactly
// one answer across the app and across the portal. The colours are
// `lib/risk.ts`'s, which are `apps/dashboard/src/lib/risk.ts`'s, which are the
// risk engine's five levels.
//
// Everything here is sized for the actual reading conditions: outdoors, one
// hand, possibly at night, possibly while being jostled. That is why type is
// large, contrast is high, and tap targets are generous.

import type { ReactNode } from "react";
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  Text,
  View,
  type StyleProp,
  type ViewStyle,
} from "react-native";
import { SafeAreaView } from "react-native-safe-area-context";

import { API_BASE_URL } from "./api";
import { LEVEL_COLOR } from "./risk";
import type { RiskLevel } from "./types";

export const C = {
  bg: "#0b1016",
  card: "#0e141b",
  cardRaised: "#131c26",
  line: "#ffffff14",
  text: "#ffffff",
  muted: "#ffffff99",
  faint: "#ffffff5c",
  accent: "#3ddc84",
  danger: "#eb5757",
  warn: "#f2c94c",
} as const;

export function Screen({
  children,
  scroll = true,
  style,
}: {
  children: ReactNode;
  scroll?: boolean;
  style?: StyleProp<ViewStyle>;
}) {
  const body = scroll ? (
    <ScrollView
      contentContainerStyle={[s.scrollBody, style]}
      showsVerticalScrollIndicator={false}
      keyboardShouldPersistTaps="handled"
    >
      {children}
    </ScrollView>
  ) : (
    <View style={[s.flex, style]}>{children}</View>
  );
  return (
    <SafeAreaView style={s.screen} edges={["top", "left", "right"]}>
      {body}
    </SafeAreaView>
  );
}

export function Card({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  return <View style={[s.card, style]}>{children}</View>;
}

export function Title({ children }: { children: ReactNode }) {
  return <Text style={s.title}>{children}</Text>;
}

export function Heading({ children }: { children: ReactNode }) {
  return <Text style={s.heading}>{children}</Text>;
}

export function Body({ children }: { children: ReactNode }) {
  return <Text style={s.body}>{children}</Text>;
}

export function Muted({ children }: { children: ReactNode }) {
  return <Text style={s.muted}>{children}</Text>;
}

export function Loading({ label }: { label?: string }) {
  return (
    <View style={s.centre}>
      <ActivityIndicator color={C.accent} />
      {label ? <Text style={s.muted}>{label}</Text> : null}
    </View>
  );
}

export function Empty({ label }: { label: string }) {
  return (
    <View style={s.centre}>
      <Text style={s.muted}>{label}</Text>
    </View>
  );
}

/** A zone's risk level, as a word and a colour together — never colour alone.
 * A control room can rely on colour; a stranger's phone in sunlight cannot,
 * and about 1 in 12 men cannot rely on red-green at all. */
export function LevelPill({ level, label }: { level: RiskLevel; label: string }) {
  return (
    <View style={[s.pill, { backgroundColor: LEVEL_COLOR[level] + "22", borderColor: LEVEL_COLOR[level] }]}>
      <View style={[s.pillDot, { backgroundColor: LEVEL_COLOR[level] }]} />
      <Text style={[s.pillText, { color: LEVEL_COLOR[level] }]}>{label}</Text>
    </View>
  );
}

export function Button({
  label,
  onPress,
  tone = "default",
  disabled = false,
}: {
  label: string;
  onPress: () => void;
  tone?: "default" | "primary" | "danger";
  disabled?: boolean;
}) {
  const toneStyle = tone === "primary" ? s.buttonPrimary : tone === "danger" ? s.buttonDanger : s.buttonDefault;
  const textStyle = tone === "primary" ? s.buttonPrimaryText : tone === "danger" ? s.buttonDangerText : s.buttonText;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled }}
      onPress={disabled ? undefined : onPress}
      style={({ pressed }) => [s.button, toneStyle, disabled && s.buttonDisabled, pressed && !disabled && s.buttonPressed]}
    >
      <Text style={[textStyle, disabled && s.buttonDisabledText]}>{label}</Text>
    </Pressable>
  );
}

/** PRD §10.3's "last updated 4 min ago" banner, and the offline state it
 * exists for. Shown whenever the data on screen did not come from just now —
 * a cached map with no honest age on it is worse than no map. */
export function StalenessBanner({ offline, text }: { offline: boolean; text: string | null }) {
  if (!text && !offline) return null;
  return (
    <View style={[s.banner, offline ? s.bannerOffline : s.bannerFresh]}>
      <View style={s.bannerRow}>
        <View style={[s.pillDot, { backgroundColor: offline ? C.warn : C.accent }]} />
        <Text style={[s.bannerText, { color: offline ? C.warn : C.muted }]}>{text}</Text>
      </View>
      {/* Which host it cannot reach. "Offline" on its own is a dead end for
          whoever has to fix it — and on a venue network the answer is usually
          "the wrong address", not "no signal". Only shown while offline, and
          it is the app's own configuration, not anybody's data. */}
      {offline ? <Text style={s.bannerDetail}>{API_BASE_URL}</Text> : null}
    </View>
  );
}

const s = StyleSheet.create({
  flex: { flex: 1 },
  screen: { flex: 1, backgroundColor: C.bg },
  scrollBody: { padding: 16, gap: 12, paddingBottom: 32 },
  centre: { flex: 1, alignItems: "center", justifyContent: "center", padding: 24, gap: 10 },

  card: {
    backgroundColor: C.card,
    borderRadius: 14,
    padding: 16,
    gap: 8,
    borderWidth: StyleSheet.hairlineWidth,
    borderColor: C.line,
  },

  title: { color: C.text, fontSize: 24, fontWeight: "700", lineHeight: 30 },
  heading: { color: C.text, fontSize: 17, fontWeight: "600" },
  body: { color: C.text, fontSize: 15, lineHeight: 22 },
  muted: { color: C.muted, fontSize: 14, lineHeight: 21 },

  pill: {
    flexDirection: "row",
    alignItems: "center",
    alignSelf: "flex-start",
    gap: 7,
    paddingVertical: 5,
    paddingHorizontal: 11,
    borderRadius: 999,
    borderWidth: 1,
  },
  pillDot: { width: 8, height: 8, borderRadius: 4 },
  pillText: { fontSize: 13, fontWeight: "700" },

  button: { paddingVertical: 15, paddingHorizontal: 18, borderRadius: 12, alignItems: "center" },
  buttonPressed: { opacity: 0.75 },
  buttonDefault: { backgroundColor: C.cardRaised, borderWidth: StyleSheet.hairlineWidth, borderColor: C.line },
  buttonPrimary: { backgroundColor: C.accent },
  buttonDanger: { backgroundColor: C.danger },
  buttonDisabled: { opacity: 0.4 },
  buttonText: { color: C.text, fontSize: 16, fontWeight: "600" },
  buttonPrimaryText: { color: "#04140a", fontSize: 16, fontWeight: "700" },
  buttonDangerText: { color: C.text, fontSize: 16, fontWeight: "700" },
  buttonDisabledText: { color: C.faint },

  banner: {
    gap: 4,
    paddingVertical: 8,
    paddingHorizontal: 12,
    borderRadius: 10,
  },
  bannerRow: { flexDirection: "row", alignItems: "center", gap: 8 },
  bannerDetail: { color: C.faint, fontSize: 11, fontFamily: "monospace" },
  bannerFresh: { backgroundColor: C.card },
  bannerOffline: { backgroundColor: "#2a2313" },
  bannerText: { fontSize: 13, fontWeight: "500" },
});
