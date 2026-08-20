// Zone-scoped, multilingual alerts that deep-link to the way out (PRD §7.3).
//
// **These are local notifications, raised on this device, and that is the
// honest architecture rather than a shortcut.** A remote push would need an
// EAS project id and a token registry, and would deliver the same sentence a
// beat later; what it would add is delivery to a phone whose app is closed,
// which is worth having and is a deployment task, not a design one. What
// matters for the claim being made here — *location-scoped so people are not
// alarmed about zones they are nowhere near* (PRD §10.1) — is decided on the
// device either way, because the device is the only thing that knows which
// zone it is in. That is the same privacy boundary lib/mesh.ts draws: the
// server never learns who to notify, because it never learns where anyone is.
//
// The rule: one notification per alert, only for the zone this phone is
// standing in, in this phone's language, and tapping it opens the Safe Route
// screen with that zone as the origin.

import { isRunningInExpoGo } from "expo";
import { Platform } from "react-native";

// **Type-only, so it is erased at compile time.** The runtime import is the
// lazy `notifications()` below. This distinction is the whole fix for the
// Expo Go crash: `expo-notifications` calls
// `requireNativeModule('ExpoNotificationsHandlerModule')` while its own module
// body evaluates, and that throws where the native module is absent. A static
// `import` here would evaluate it the moment anything imported this file —
// which `app/_layout.tsx` does — taking down the root route before expo-router
// ever sees its default export.
import type * as ExpoNotifications from "expo-notifications";

import type { Alert, TwinVenue } from "./types";
import type { Lang, StringKey } from "./i18n";

const CHANNEL_ID = "crowd-alerts";

let handlerInstalled = false;
//: `undefined` = not tried yet, `null` = deliberately unavailable.
let module_: typeof ExpoNotifications | null | undefined;
let warned = false;

/** The real `expo-notifications`, or `null` in a runtime that cannot host it.
 *
 * `null` means exactly one thing — **Expo Go**, where Android notification
 * support was removed in SDK 53. It is not a stub, a mock, or a degraded mode:
 * there is no substitute implementation anywhere in this file. In a
 * development build or a release build this returns the real module and every
 * notification feature behaves exactly as PRD §7.3 specifies.
 *
 * Metro still bundles the package (it resolves `require` statically), so
 * deferring the call costs nothing at build time and only changes *when* the
 * module body runs — which is the difference between a crash on launch and a
 * capability that is honestly absent.
 */
function notifications(): typeof ExpoNotifications | null {
  if (module_ !== undefined) return module_;
  if (isRunningInExpoGo()) {
    module_ = null;
    if (!warned) {
      warned = true;
      console.warn(
        "[CrowdShield] Notifications are off: Expo Go dropped Android notification " +
          "support in SDK 53. Every other screen works here. Use the EAS development " +
          "build (npm run build:dev) to test alerts — see docs/COMPANION.md §5.",
      );
    }
    return null;
  }
  module_ = require("expo-notifications") as typeof ExpoNotifications;
  return module_;
}

/** Whether this runtime can raise a notification at all. Exported so a screen
 * can *say so* rather than appear broken. */
export function notificationsAvailable(): boolean {
  return notifications() !== null;
}

/** Foreground behaviour. A crowd-safety alert is exactly the kind that should
 * interrupt: banner and list, no badge (a count of past dangers helps nobody).
 *
 * **Deliberately not a module-level side effect.** `app/_layout.tsx` imports
 * this module, and anything that runs at import time there runs before the
 * root route has a default export to give expo-router. A throwing top-level
 * call does not surface as "notifications failed" — it surfaces as *"Route
 * ./_layout.tsx is missing the required default export"*, which sends you
 * looking at the wrong file entirely. Setting the handler on first use keeps
 * importing this module inert.
 */
function ensureHandler(): void {
  if (handlerInstalled) return;
  const N = notifications();
  if (!N) return;
  N.setNotificationHandler({
    handleNotification: async () => ({
      shouldPlaySound: true,
      shouldSetBadge: false,
      shouldShowBanner: true,
      shouldShowList: true,
    }),
  });
  handlerInstalled = true;
}

/** Called once, from the root layout. Safe to call again. */
export async function configureNotifications(): Promise<boolean> {
  const N = notifications();
  if (!N) return false;
  ensureHandler();
  if (Platform.OS === "android") {
    // Required on Android 8+, and it must exist before permission is asked.
    await N.setNotificationChannelAsync(CHANNEL_ID, {
      name: "Crowd safety alerts",
      importance: N.AndroidImportance.MAX,
      vibrationPattern: [0, 250, 250, 250],
      lightColor: "#eb5757",
    });
  }
  const { status } = await N.requestPermissionsAsync({
    ios: { allowAlert: true, allowBadge: false, allowSound: true },
  });
  return status === "granted";
}

/** What a tapped notification carries back — enough for the router to open
 * the right screen without re-deriving anything. */
export interface AlertNotificationData {
  kind: "zone-alert";
  zoneId: string;
}

export function alertDataOf(response: ExpoNotifications.NotificationResponse): AlertNotificationData | null {
  const data = response.notification.request.content.data as Partial<AlertNotificationData> | undefined;
  if (data?.kind === "zone-alert" && typeof data.zoneId === "string") {
    return { kind: "zone-alert", zoneId: data.zoneId };
  }
  return null;
}

/** Alert ids already raised on this device, so a poll every four seconds
 * does not become a notification every four seconds. Module-level rather than
 * a hook's state because it must survive a screen unmounting. */
const notified = new Set<string>();

/** Forget what has been notified — used when the operator resets the
 * scenario, so a rehearsal can be run twice. */
export function resetNotified(): void {
  notified.clear();
}

export interface NotifyOptions {
  alerts: Alert[];
  /** The zone this phone is in. `null` means notify about nothing: a person
   * outside the venue does not need to be alarmed about it. */
  zoneId: string | null;
  twin: TwinVenue | null;
  lang: Lang;
  t: (key: StringKey, n?: string | number) => string;
}

/** Raise a notification for any *new* alert on this phone's own zone.
 *
 * Returns the alert ids it raised, which is what makes this testable and what
 * the caller uses to avoid double-counting. */
export async function notifyZoneAlerts({ alerts, zoneId, twin, t }: NotifyOptions): Promise<string[]> {
  if (!zoneId) return [];
  // Both this and configureNotifications() are kicked off on mount, and that
  // one is async — so the first alert of a session could otherwise be handed
  // to a handler that is not installed yet.
  const N = notifications();
  if (!N) return [];
  ensureHandler();
  const raised: string[] = [];
  for (const alert of alerts) {
    if (alert.zone_id !== zoneId || notified.has(alert.id)) continue;
    // Green and amber are conditions, not warnings. Interrupting someone's
    // day to tell them a place is busy is how an app gets muted before the
    // day it matters.
    if (alert.level === "green" || alert.level === "amber") continue;

    notified.add(alert.id);
    const zoneName = twin?.zones.find((z) => z.id === alert.zone_id)?.name ?? alert.zone_id;
    await N.scheduleNotificationAsync({
      content: {
        title: t("notify.title"),
        body: t("notify.body", zoneName),
        data: { kind: "zone-alert", zoneId: alert.zone_id } satisfies AlertNotificationData,
        ...(Platform.OS === "android" ? { channelId: CHANNEL_ID } : {}),
      },
      trigger: null, // immediately
    });
    raised.push(alert.id);
  }
  return raised;
}

/** Subscribe to notification taps; returns the unsubscribe function.
 *
 * This exists so `app/_layout.tsx` never imports `expo-notifications` itself.
 * A route file is the worst possible place for a vendor module with a native
 * dependency: if it throws while evaluating, expo-router does not report a
 * notification problem, it reports that the route has no default export. One
 * module owning the whole vendor surface means there is exactly one place that
 * can have that problem, and it is not a route.
 *
 * In Expo Go this returns a no-op unsubscribe and no listener is registered —
 * there is nothing to listen to, because nothing can be delivered.
 */
export function addAlertResponseListener(onAlert: (data: AlertNotificationData) => void): () => void {
  const N = notifications();
  if (!N) return () => {};
  const sub = N.addNotificationResponseReceivedListener((response) => {
    const data = alertDataOf(response);
    if (data) onAlert(data);
  });
  return () => sub.remove();
}
