import { Tabs, router } from "expo-router";
import { Pressable, Text } from "react-native";

import { useApp } from "../../lib/app-state";
import { C } from "../../lib/ui";

/** PRD §10.2's marshal app. Three tabs rather than four: Escalate is not a
 * screen here — it is a button on the Zone Brief, where a marshal already is
 * when they have something to escalate. */
export default function MarshalLayout() {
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
      <Tabs.Screen name="tasks" options={{ title: t("tab.tasks") }} />
      <Tabs.Screen name="brief" options={{ title: t("tab.brief") }} />
      <Tabs.Screen name="roster" options={{ title: t("tab.roster") }} />
    </Tabs>
  );
}
