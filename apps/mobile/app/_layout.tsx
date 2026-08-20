import { Stack, router } from "expo-router";
import { StatusBar } from "expo-status-bar";
import { useEffect } from "react";
import { SafeAreaProvider } from "react-native-safe-area-context";

import { AppProvider, useApp } from "../lib/app-state";
import { addAlertResponseListener, configureNotifications, notifyZoneAlerts } from "../lib/notify";
import { C } from "../lib/ui";

/** Everything that has to happen once, above every screen: permission for
 * notifications, the watcher that raises them, and the handler that opens the
 * right screen when one is tapped.
 *
 * It lives in a child of `AppProvider` rather than in the provider itself
 * because raising a notification is a *view* concern — it is the app telling
 * its user something — and the provider's job is to know things. Keeping the
 * two apart is what lets `notifyZoneAlerts` be an ordinary function with no
 * React in it at all.
 *
 * Nothing here imports `expo-notifications`. Every call goes through
 * `lib/notify`, which loads the native module lazily and only where it exists;
 * in Expo Go these three effects run, do nothing, and the rest of the app
 * launches normally.
 */
function AlertNotifications() {
  const { alerts, zoneId, twin, lang, t, consent } = useApp();

  useEffect(() => {
    if (consent === null) return; // not yet asked; asking twice is a dark pattern
    configureNotifications();
  }, [consent]);

  useEffect(() => {
    notifyZoneAlerts({ alerts, zoneId, twin, lang, t });
  }, [alerts, zoneId, twin, lang, t]);

  useEffect(() => {
    // PRD §7.3's "deep-link to route". A person who taps a crowding warning
    // wants one thing, and it is not a dashboard.
    //
    // Subscribed through lib/notify rather than through `expo-notifications`
    // directly: this file is a route, and a route that imports a native module
    // can fail in a way expo-router reports as a missing default export.
    return addAlertResponseListener((data) => {
      router.push({ pathname: "/route", params: { from: data.zoneId } });
    });
  }, []);

  return null;
}

export default function RootLayout() {
  return (
    <SafeAreaProvider>
      <AppProvider>
        <StatusBar style="light" />
        <AlertNotifications />
        <Stack
          screenOptions={{
            headerStyle: { backgroundColor: C.card },
            headerTintColor: C.text,
            headerTitleStyle: { fontWeight: "600" },
            contentStyle: { backgroundColor: C.bg },
          }}
        >
          <Stack.Screen name="index" options={{ headerShown: false }} />
          <Stack.Screen name="consent" options={{ headerShown: false, gestureEnabled: false }} />
          <Stack.Screen name="(visitor)" options={{ headerShown: false }} />
          <Stack.Screen name="(marshal)" options={{ headerShown: false }} />
          <Stack.Screen name="escalate" options={{ title: "Escalate", presentation: "modal" }} />
          <Stack.Screen name="settings" options={{ title: "Settings", presentation: "modal" }} />
          <Stack.Screen name="privacy" options={{ title: "Privacy", presentation: "modal" }} />
        </Stack>
      </AppProvider>
    </SafeAreaProvider>
  );
}
