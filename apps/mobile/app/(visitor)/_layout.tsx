import { Tabs, router } from "expo-router";
import { Pressable, Text } from "react-native";

import { useApp } from "../../lib/app-state";
import { C } from "../../lib/ui";

/** PRD §10.1's five screens. Order is the order of need: where am I, what
 * does the venue look like, how do I get out, what am I being warned about,
 * and — last, because it is the only one you go looking for — tell someone. */
export default function VisitorLayout() {
  const { t } = useApp();
  return (
    <Tabs
      screenOptions={{
        headerStyle: { backgroundColor: C.card },
        headerTintColor: C.text,
        tabBarStyle: { backgroundColor: C.card, borderTopColor: C.line },
        tabBarActiveTintColor: C.accent,
        tabBarInactiveTintColor: C.faint,
        headerRight: () => (
          <Pressable accessibilityRole="button" onPress={() => router.push("/settings")} hitSlop={12}>
            <Text style={{ color: C.muted, fontSize: 22, paddingHorizontal: 16 }}>⚙</Text>
          </Pressable>
        ),
      }}
    >
      <Tabs.Screen name="home" options={{ title: t("tab.home") }} />
      <Tabs.Screen name="map" options={{ title: t("tab.map") }} />
      <Tabs.Screen name="route" options={{ title: t("tab.route") }} />
      <Tabs.Screen name="alerts" options={{ title: t("tab.alerts") }} />
      <Tabs.Screen name="report" options={{ title: t("tab.report") }} />
    </Tabs>
  );
}
