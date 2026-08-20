# CrowdShield Companion

The phone app (PRD §10), and the parts of the backend that exist only to serve
it. Phase 7.

---

## 1. What it is

Two roles, one binary. Role is chosen at first launch and switchable in
settings, and it changes which tab bar you get — not which app you installed.

| | Visitor (§10.1) | Marshal (§10.2) |
|---|---|---|
| | **Home** — your zone, its level in your language, wait estimate | **Tasks** — assigned work, forward-only status, claimable zone queue |
| | **Map** — venue risk-coloured, your zone outlined | **Brief** — upstream pressure, then your own zone |
| | **Route** — risk-weighted way out, with *why* | **Roster** — who is where, and which hot zones have nobody |
| | **Alerts** — your zone first, elsewhere quietly | **Escalate** — the same report form, marked marshal-verified |
| | **Report** — category grid, photo, auto zone-tagged, offline queue | |

Shared: **Consent** (§10.4), **Privacy** (§10.1), **Settings** — role,
language, marshal identity.

---

## 2. The privacy boundary, and where it moved

Phase 3 built Lane A as one hook: read sensors, resolve a zone, transmit.
Phase 7 splits it in two, and the split *is* PRD §10.4.

```
  expo-location ─┐
  accelerometer ─┤   useDeviceZone()      runs for anyone who has answered
                 ▼                        the consent question at all
       zone_id · motion_state · speed_bucket
  ─────────────────── PRIVACY BOUNDARY ───────────────────
                 ▼   useMeshReporter()    runs only for "Contribute"
       POST /v1/mesh/reports every 12 s
```

The reason is that **"Alerts only" has to be a fully functional mode**, not a
degraded one, or the consent choice is not free. A phone that stopped
resolving its own zone would lose zone-scoped alerts, the "you are in" card
and the route out — which would make "Alerts only" the punishment option and
the consent screen a dark pattern with extra steps. Splitting the hook is what
makes the claim on that screen true.

Nothing below the boundary changed: the same five fields, the same 12-second
cadence, the same 15-minute ephemeral id. `MeshReport` still has no field a
coordinate could live in.

### The one identified record in the system

A marshal is not anonymous, and `app/marshals.py` says so at the top. They are
on shift, carrying a venue id, and §10.2's Roster exists so coverage gaps are
visible — which is impossible to do anonymously. Presence is still zone-level
(`MarshalCheckIn` has no coordinate field either), still ephemeral (a marshal
who stops reporting for five minutes drops off rather than greying out), and
still cleared by a scenario reset.

`test_presence_has_no_field_a_coordinate_could_live_in` pins that boundary in
the schema rather than in a convention.

---

## 3. Degraded mode (§10.3)

> *The moment a network fails is the moment a crowd is most dangerous.*

Three tables in `expo-sqlite` (`lib/db.ts`):

| Table | Holds | Read by |
|---|---|---|
| `cache` | last good twin, zone states, alerts, and one safe route per origin zone — each with the wall-clock time it **arrived** | every screen, before any request is made |
| `queued_reports` | incident reports filed with no connectivity | the poll loop, on the next success |
| `kv` | consent, role, language, marshal id | the gate at `/`, before it decides anything |

**Cache first, network second, always.** No screen waits on a request before
it renders. `lastUpdated` is the time data arrived, not the time it was asked
for, which is what makes the staleness banner honest.

**The cached route is the server's, not the phone's.** The phone has the twin
cached and could compute a shortest path offline — but it has no risk scores
offline, and a shortest path under a heading that says "safest way out" would
be a lie told at the worst possible moment. So the Route screen shows the last
route the risk engine actually scored, labelled *"Saved route — the venue may
have changed."*

**The flush rides on the poll.** A successful `/v1/state` is the moment
connectivity is known-good, so it is the moment queued reports are posted —
rather than a timer that guesses, or a screen that only flushes while open.

---

## 4. Upstream pressure (§10.2's Zone Brief)

The brief's headline is not the zone's density. A marshal standing in a zone
can see how full it is; what they cannot see is the crowd two zones back.

```
GET /v1/zones/Z05/brief

  "15,983 people will reach you in 1.5 min."

  Z04  Inner Approach     15,959    120.0 m   1.5 min  [amber]
  Z03  Security Check         12    160.0 m   2.0 min  [green]
  Z01  North Approach         12    200.0 m   2.5 min  [green]
```

Three decisions worth stating:

- **It walks `INBOUND_NEXT`, the simulator's pilgrimage routing, not the
  twin's adjacency.** Adjacency would count the zone people are *leaving* as
  pressure heading toward them. This is the same map the intervention engine
  reasons about upstream with, so a marshal's brief and the operator's options
  describe the same venue.
- **ETA is free-flow walking time**, which is optimistic — a dense crowd walks
  slower than 1.34 m/s. Optimistic is the right bias: a marshal told six
  minutes who gets eight has lost nothing; one told eight who gets six has
  lost everything.
- **The sentence is composed server-side.** The phone and the portal quote the
  same words, for the same reason `InterventionAction.label` exists.

---

## 5. Notifications (§7.3)

**Local, raised on the device, and that is the architecture rather than a
shortcut.** The claim being made is *location-scoped so people are not alarmed
about zones they are nowhere near* — and that is decided on the device either
way, because the device is the only thing that knows where it is. The server
never learns who to notify, because it never learns where anyone is.

Rules: one notification per alert id; only for the zone this phone is standing
in; only Orange and above (interrupting someone to say a place is busy is how
an app gets muted before the day it matters); in this phone's language; and
tapping it deep-links to the Safe Route screen with that zone as the origin.

What a remote push would add is delivery when the app is closed. That needs an
EAS project id and a token registry, and it is a deployment task rather than a
design one — `notifyZoneAlerts` would keep its signature.

### Notifications need a development build; the rest of the app does not

A physical Android test found this, twice. `expo-notifications` dropped
Android notification support from Expo Go in SDK 53, and the module is not
merely limited there — `expo-notifications/build/NotificationsHandler.js`
calls `requireNativeModule('ExpoNotificationsHandlerModule')` while its own
module body evaluates, which **throws** when the native module is absent.

The failure is worth describing precisely, because it does not look like
itself. `app/_layout.tsx` imported `lib/notify.ts`, which imported
`expo-notifications`; the throw meant the root layout module never finished
evaluating, and expo-router reported:

> Route "./_layout.tsx" is missing the required default export.

The default export was always there (line 52). The message is a symptom of a
module graph that failed one level down, and it sends you to the wrong file.

**The fix is to load the module lazily, not to weaken it.** `lib/notify.ts`
now imports `expo-notifications` in two separate ways:

```ts
import type * as ExpoNotifications from "expo-notifications";  // erased by Babel
...
module_ = require("expo-notifications");                        // inside notifications()
```

`import type` is erased at compile time, so it cannot execute anything. The
runtime load happens inside `notifications()`, which returns `null` when
`isRunningInExpoGo()` — so in Expo Go the module body never runs, nothing
throws, and every other screen launches normally. In a development or release
build it returns the real module and **every notification feature is exactly
as specified**: same handler, same channel, same listener, same deep link.

There is **no substitute implementation** anywhere in this file. `null` means
"this runtime cannot do it", not "here is a pretend one". `notifyZoneAlerts`
returns `[]`, `configureNotifications` returns `false`, and
`addAlertResponseListener` returns a no-op unsubscribe — because there is
genuinely nothing to schedule or listen to. `notificationsAvailable()` is
exported so a caller can say so honestly rather than appear broken, and a
one-time `console.warn` names the reason and the fix.

Two structural rules came out of it:

1. **No route file imports a vendor module with a native dependency.**
   `app/_layout.tsx` subscribes through `addAlertResponseListener()` rather
   than calling `addNotificationResponseReceivedListener` itself. One module
   owns the whole `expo-notifications` surface, so there is exactly one place
   that can have this class of problem — and it is not a route.
2. **No module-level side effects in that module.** `setNotificationHandler`
   lives in `ensureHandler()`, called from `configureNotifications()` and
   again from `notifyZoneAlerts()` (both start on mount, and the first is
   async, so the second call closes the race).

### The same rule applies to the map, and for the same reason

`expo-notifications` was not the only module doing this, and finding the second
one the hard way is why the rule below is stated as a rule.

`react-native-maps` reaches
`TurboModuleRegistry.getEnforcing('RNMapsAirModule')` in
`src/specs/NativeAirMapsModule.ts` while its own body evaluates. `getEnforcing`
throws when the native side is missing, and **react-native-maps is a
third-party native module, so it is not in the Expo Go client at all** — every
version, not just on some SDKs. Both the Map screen and the Safe Route screen
imported it directly, so opening the visitor tabs crashed Expo Go.

An earlier version of this document said react-native-maps was fine in Expo Go
because it appears in `expo/bundledNativeModules.json`. **That was wrong.**
That file records the version the SDK *pins*, not what the Expo Go binary
*contains*; third-party native modules are pinned there and are still absent.

`components/venue-map.tsx` now owns the whole `react-native-maps` surface, with
the same type-only import + guarded lazy `require`, and it unifies the two map
surfaces that had been drawing the same zone polygons from two copies of the
same code. Where the map cannot draw, the Map screen falls back to the zone
list — the same names and levels the colours were carrying, which is honest
about being a list rather than pretending to be a map.

### The rule

> **No screen imports a native module directly. One module owns each native
> dependency, loads it lazily, and answers honestly when it is absent.**

Two modules hold to it — `lib/notify.ts` and `components/venue-map.tsx` — and
`app/_layout.tsx` imports neither vendor package.

### Verified mechanically, not by eye

A walk over the whole startup surface (29 local modules, 13 packages) checks
every package that calls `getEnforcing` or `requireNativeModule` at import time
and reports which are imported eagerly:

```
package                    Expo Go          value imports  verdict
expo-notifications         in Expo Go       0              OK (lazy/type-only)
react-native-maps          NOT in Expo Go   0              OK (lazy/type-only)
expo-location/-sensors/…   in Expo Go       1 each         OK (first-party)
react-native               in Expo Go       16             OK (first-party)

PASS: no third-party native module is imported eagerly on the startup path.
```

Running both owning modules through `@babel/preset-typescript` confirms the
only executable reference left in each is the `require` inside its function.

---

## 6. Eight languages (§7.8)

The same eight as `config.yaml`'s `ai.languages`, in the same order, so a push
notification and the screen it opens read in the same language.

**These are static UI strings, hand-written, not model output.** The AI layer
translates *broadcasts* — words an operator approved for a specific crowd at a
specific moment (§8.2). It does not translate the app's chrome, and it must
not: a safety instruction that reads differently each build is not one anybody
can be trained on.

Completeness is enforced by the compiler — every language is a
`Record<StringKey, string>`, so a missing key fails `tsc` rather than falling
back at runtime in front of somebody. A missing *language* falls back to
English rather than to the key: slightly wrong beats `route.none` on a screen
someone is relying on.

The language switcher is **on the consent screen**, above the choice. Someone
who cannot read the consent notice has not consented to anything.

> These should be reviewed by native speakers before a real deployment. They
> are short and plain by design, but they are one author's, not a translator's.

---

## 7. API added in this phase

| Method | Path | For |
|---|---|---|
| `GET` | `/v1/marshals` | Roster — who is on duty, where, and how much they carry |
| `POST` | `/v1/marshals/{id}/presence` | A marshal's phone reporting in (zone-level) |
| `GET` | `/v1/zones/{id}/brief` | Zone Brief — live state plus upstream pressure |

One thing PRD §10.2 asks for is **not** implemented, and the app does not
pretend otherwise: *"Escalate — verified on-ground report, weighted higher
than citizen reports in fusion."* A marshal's report is marked as one and
promotes the incident record above a citizen-only cluster
(`app/incidents.py`), but the manual observation that reaches the risk engine
derives its jostle fraction from corroboration count alone — role plays no
part in it. Making role a fusion weight is a calibration decision with no
evidence behind it, and inventing a multiplier would be exactly the kind of
unsourced constant `docs/RISK_MODEL.md` refuses everywhere else.

Everything else the app uses already existed: `/v1/twin`, `/v1/state`,
`/v1/alerts`, `/v1/routes/safe`, `/v1/incidents`, `/v1/tasks`,
`/v1/marshals/{id}/tasks`, `/v1/mesh/reports`.

---

## 8. Building it

### Which runtime for which test

Expo Go now **launches and is usable** (§5) — it just cannot raise a
notification. So:

| Phase 7 test | Runtime |
|---|---|
| 7.1 Home — zone card, level word, wait estimate | Expo Go |
| 7.4 Report — category grid, camera, offline queue + flush | Expo Go |
| 7.5 Marshal — tasks, status transitions, brief, roster | Expo Go |
| 7.6 Consent + Privacy screens | Expo Go |
| 7.8 Language switcher, device-locale default | Expo Go |
| 7.2 Safe Route — the steps list, the *why*, the cached-route banner | Expo Go |
| **7.2 Safe Route — the drawn polyline** | **Development build** |
| **7.1/7.7 The map itself — risk colours, your zone outlined** | **Development build** |
| **7.3 Notifications — delivery, language, deep-link to route** | **Development build** |
| **7.7 Offline mode — the airplane-mode map** | **Development build** |
| **The exit gate, as one unbroken run** | **Development build** |

Anything map-shaped or notification-shaped needs the development build; the
data, navigation, storage, i18n and consent layers are all testable in Expo Go.
Note that 7.7's exit gate is explicitly *"the map renders"*, so the offline
test only really counts on the development build — Expo Go can still exercise
the queue-and-flush half of it.

The exit gate belongs on the development build even though nothing in it is a
notification: its point is that the whole app holds together on a real phone,
and running it on a runtime with a known missing capability makes the result
arguable.

`npm run start:go` starts the dev server for Expo Go; `npm run start:dev`
starts it for the development build. Plain `npm start` offers both and lets you
press `s` to switch — it deliberately does **not** default to `--dev-client`,
because that QR is a `crowdshield://` deep link and scanning it with Expo Go
fails before any app code runs.

### The development build

```sh
npm install -g eas-cli        # once
eas login
eas init                      # writes extra.eas.projectId into app.json
eas build --profile development --platform android
```

The result is an installable APK (`development` sets `developmentClient: true`,
`distribution: "internal"`, `android.buildType: "apk"`). Install it once, then
run the dev server against it:

```sh
EXPO_PUBLIC_API_URL=http://<your-lan-ip>:8000 npx expo start --dev-client
```

`EXPO_PUBLIC_*` is inlined by Metro at bundle time, and for a development
build Metro runs **on the dev machine** — so the API URL comes from the shell
running `expo start`, not from `eas.json`. A phone cannot reach `localhost`,
so it has to be the machine's LAN address (`10.0.2.2` for an emulator).

---

## 9. What is verified, and what is not

**Verified:**

- The app **builds as an Android development build target**: `expo-doctor`
  21/21, the Expo config resolves, Metro bundles, and `expo prebuild` produces
  a valid native project with the right applicationId and permission set.

- 20 backend tests for the roster and the brief (`tests/test_marshals.py`,
  plus six at the HTTP level in `tests/test_api.py`), including that upstream
  follows routing rather than adjacency, that ETA matches the twin's real
  geometry, that a stale marshal drops off, that open-task counts are derived
  rather than stored, and that presence rejects a coordinate.
- The app **type-checks clean** (`npx tsc --noEmit`), which is also what proves
  every language carries every string.
- The app **bundles clean** for Android through Metro (`npx expo export
  --platform android`) — every import in every screen resolves.
- The endpoints answered correctly against a live server, including the
  headline reading *"15,983 people will reach you in 1.5 min."* at t=25 of the
  darshan surge.

**Not verified:**

- **Phase 7's exit gate itself.** "On a real phone in airplane mode, the map
  renders, your zone resolves, and a cached safe-exit route displays with an
  honest staleness banner. Re-enable the network and a queued incident report
  flushes." This needs a physical device with a real GPS fix and a real radio,
  and it has not been run. The logic it exercises is written and reviewable —
  cache-first reads in `lib/app-state.tsx`, the queue in `lib/db.ts`, the flush
  in the poll loop — but written and reviewable is not the same as run.
- **Notification delivery.** `expo-notifications` needs a device or emulator;
  the scheduling call and its trigger shape are written against the SDK 57
  docs and have not fired.
- **The camera path.** `expo-image-picker` likewise.
- There are **no tests on the mobile side** — the project has never had a
  React Native test runner, and Phase 7 did not add one.

`npx expo-doctor` reports **21/21**. Getting there meant fixing a real
dependency defect: `react-dom` was never declared in `package.json`, so npm
floated it to `19.2.8`, whose peer is `react@^19.2.8` — unsatisfiable against
the `react@19.2.3` that Expo SDK 57 pins. That blocked *every* subsequent
install. Declaring `react-dom` at the SDK-pinned `19.2.3` (per
`expo/bundledNativeModules.json`) resolved it, after which `expo install --fix`
brought the four drifted packages up cleanly.

The Android build config is verified by generating the native project
(`npx expo prebuild --platform android`) and reading the merged manifest:
`applicationId` is `dev.crowdshield.companion`, `POST_NOTIFICATIONS` and
`VIBRATE` are present, the notification channel meta-data is `crowd-alerts`
matching `notify.ts`'s `CHANNEL_ID`, and `RECORD_AUDIO` carries
`tools:node="remove"` — `expo-image-picker` adds it by default for video, and
this app only ever takes stills, so the plugin is configured with
`microphonePermission: false` to both skip and block it. The generated
`android/` directory is not kept; this project stays on CNG.
