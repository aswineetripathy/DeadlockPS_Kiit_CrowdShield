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

**And when there is no cached route either, the screen says which kind of
nothing it has.** The cache is keyed per origin zone, so the first visit from a
zone this phone has never been in — which is every zone, the first time — has
nothing to fall back on. A `409` from the routing engine means every way out of
this zone is shut: real, and worth saying. A refused connection, a timeout or a
`500` means this phone did not get an answer. The screen used to print *"No
route available right now"* for both, which in the second case tells someone
standing in a crowd that there is no way out on the strength of a dropped
packet. `lib/api.ts` now throws a typed `ApiError` carrying the status so the
two can be separated, and the second case says *"Cannot check the safest way
out right now"* over the base URL it tried. It is the same class of mistake the
paragraph above refuses, and it was found by an on-device Phase 7 run.

**The flush rides on the poll.** A successful `/v1/state` is the moment
connectivity is known-good, so it is the moment queued reports are posted —
rather than a timer that guesses, or a screen that only flushes while open.

**And the map has nothing to fetch.** It is drawn from the cached twin rather
than assembled from tiles (§5), so "the map renders in airplane mode" is a
property of the code and not a bet on somebody's tile cache surviving. The one
thing the cache cannot supply offline is a route the risk engine has not
already scored for that origin — which is why the Route screen labels a cached
route rather than computing a new one.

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

### The map has no native dependency at all

`react-native-maps` was the second module caught doing this, and finding it the
hard way is why the rule below is stated as a rule. It reaches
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

The first fix was the same lazy-load treatment `lib/notify.ts` gets. It worked,
and it was still the wrong answer, because the dependency itself was the wrong
answer. On Android `react-native-maps` renders through the **Google Maps SDK**,
which refuses to initialise without an API key and throws
`IllegalStateException: API key not found` from native during view attachment —
where no JavaScript error boundary can reach it. So the app carried a hard
dependency on a billed Google Cloud project, a native rebuild, and a live tile
server, in order to draw fourteen rectangles whose coordinates it already had.

**So the map is now drawn, not fetched.** `components/venue-map.tsx` projects
the twin's own polygons into positioned `View`s; `lib/venue-map.ts` is the
projection. The venue is 540 m × 450 m of axis-aligned rectangles at 20.2961°N,
85.8412°E, and at that scale an equirectangular projection is exact to well
under a pixel — it is the same one `scripts/gen_twin.py` generated the venue
with and the same one `app/twin.py::to_local_m` inverts, using the twin's own
`origin_lat`, so the plan on the phone and the metres the risk engine reasons
in are the same geometry rather than two nearly-equal ones.

What that buys, in the order it matters:

1. **The airplane-mode map is true by construction.** §10.3 requires the map to
   render with no connectivity. With tiles that is a promise about somebody's
   cache; with a drawn plan there is nothing to fetch, ever. The twin is cached
   in SQLite on first launch, so the map draws from the moment the app has been
   online once.
2. **No API key, no billing, no Google Cloud project, no third-party account.**
3. **No native module**, so the map runs in Expo Go and in an
   already-installed development build with no rebuild — which closes the last
   gap in the rule below. The app now owns exactly *one* native dependency
   (`lib/notify.ts`), not two.

The cost is real and worth stating: there is no satellite or street imagery
under the venue, so a visitor loses outside-world context, and there is no pan
or zoom. At venue scale neither was the answer to "where do I go" — §10.1 asks
for *"venue map, zones risk-coloured, your position"*, which is what a plan is.

Two details of the drawing are decisions rather than defaults:

- **Aspect ratio is preserved and the spare space is letterboxed.** The shape
  of a corridor is information — §4.1's cut-vertex is a *narrow* passage — and
  a plan stretched to fill the screen would be drawing a different venue.
- **No zone is drawn thinner than 16 px**, grown symmetrically about its
  centre, and a zone's outline is clamped to a fifth of its shorter side. The
  East Corridor is 6 m wide and is the most important zone in the venue; true
  to scale on a phone it is four pixels, most of which its own 3 px "you are
  here" border would consume, leaving a zone with no visible risk colour and no
  tap target. It is the minimum-symbol-size rule any printed map applies to a
  footpath, and it is the only place the plan departs from the twin's metres.

`VenueMapProps` is unchanged from the react-native-maps implementation, so the
drawing swapped underneath both screens without either of them being rewritten
— which was the point of giving the module a narrow interface in the first
place. Two things did go: `mapsAvailable()` and the Map screen's zone-list
fallback behind it. That list existed to show the zone names and levels the
colours were carrying *where the map could not draw*, and there is no longer
such a runtime — a plan needs fourteen `View`s. Keeping a branch that can never
be taken would be keeping a claim that is no longer true.

One honest gap in the route drawing: a route out of the venue ends at
`OUTSIDE`, which is not a zone and has no polygon, so the line stops at the
last zone inside the fence. The emphasised marker is therefore the route's
*origin* — where the person holding the phone is, the one end the component can
be certain of — and nothing on the plan claims to be the exit door.

### The rule

> **No screen imports a native module directly. One module owns each native
> dependency, loads it lazily, and answers honestly when it is absent.**

One module holds to it now — `lib/notify.ts` — because the other one no longer
has a native dependency to own. `app/_layout.tsx` imports no vendor package.

### Verified mechanically, not by eye

A walk over the whole startup surface (29 local modules, 13 packages) checks
every package that calls `getEnforcing` or `requireNativeModule` at import time
and reports which are imported eagerly:

```
startup graph: 29 local modules, 13 packages

package                       value  type   bridge-at-import  verdict
expo-notifications            0      1      14                OK (type-only)
expo-location/-sensors/…      1 each 0      2..16             OK (first-party)
react-native                  16     0      1                 OK (first-party)
react-native-safe-area-context 2     0      0                 OK (no native bridge)

PASS: no third-party native module is imported eagerly on the startup path.
```

The same walk reports what `components/venue-map.tsx` imports —
`react`, `react-native`, and three local modules — and that it contains **zero
`require()` calls**. There is nothing left in the map to load lazily.

A string scan of the exported Android bundle is the other half of the check:
`RNMapsAirModule`, `react-native-maps`, `AirGoogleMap`, `googleMaps`,
`maps.googleapis`, `MapView`, `Polyline`, `maplibre` and `mapbox` all appear
zero times, and the only hosts anywhere in the 3 MB bundle are documentation
links in framework error messages plus Expo's own dev-server and update URLs.
No tile server, no map SDK, nothing for the map to fetch.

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
| 7.1 The map — risk colours, your zone outlined, tap for detail | Expo Go |
| 7.2 Safe Route — the drawn line, the steps list, the *why*, the cached banner | Expo Go |
| 7.4 Report — category grid, camera, offline queue + flush | Expo Go |
| 7.5 Marshal — tasks, status transitions, brief, roster | Expo Go |
| 7.6 Consent + Privacy screens | Expo Go |
| 7.7 Offline mode — the airplane-mode map | Expo Go |
| 7.8 Language switcher, device-locale default | Expo Go |
| Anything needing a real zone | Any runtime, via Settings → Simulate your zone |
| **7.3 Notifications — delivery, language, deep-link to route** | **Development build** |
| **The exit gate, as one unbroken run** | **Development build** |

Only notifications need the development build now. The map moved back to this
column when it stopped being a native module (§5): drawing the plan needs
nothing Expo Go does not already have, which also means the airplane-mode half
of 7.7 is testable without a build.

The exit gate itself still belongs on the development build even though nothing
in it is a notification: its point is that the whole app holds together on a
real phone, and running it on a runtime with a known missing capability makes
the result arguable.

`npm run start:go` starts the dev server for Expo Go; `npm run start:dev`
starts it for the development build. Plain `npm start` offers both and lets you
press `s` to switch — it deliberately does **not** default to `--dev-client`,
because that QR is a `crowdshield://` deep link and scanning it with Expo Go
fails before any app code runs.

### What a device run needs that a bundle check cannot tell you

**A backend the phone can actually reach.** Uvicorn binds to `127.0.0.1`
unless told otherwise, and `127.0.0.1` on a phone is the phone. Every run
command in this repo now says `--host 0.0.0.0`; a host firewall (Fedora ships
`firewalld` enabled) will still block the port even when uvicorn is bound
right. `curl http://<lan-ip>:8000/healthz` from a second device is the check,
and it takes five seconds.

This is worth stating separately from the API-URL note below because the two
failures look identical on screen and are fixed in different places. The
Companion prints the base URL it is using under the staleness banner and in the
Safe Route screen's empty state precisely so the two can be told apart without
a debugger.

**A way to be inside the venue.** The twin is a real place — 20.2961°N,
85.8412°E, Bhubaneswar — and `lib/geo.ts`'s point-in-polygon test is honest
about a phone that is somewhere else. "You are not inside the venue" is the
correct answer and a useless one when the thing being tested is the app.

So Settings carries a **development-only zone picker**, gated on `__DEV__` so
it compiles away in a release build and a stored value is ignored there. It
substitutes the resolved zone *at its source* (`lib/app-state.tsx`), so there
is still exactly one notion of "your zone" and every consumer — Home, the route
origin, report tagging, marshal presence, the notification filter — exercises
the code it would in the venue. It does not touch the privacy boundary: still
zone-level, still transmitted only with consent.

**A reachable backend.** `localhost` is the one default that is always wrong
on a phone: it means the phone, so the app fails silently for ever and the only
symptom on screen is the word "Offline". That is exactly what the first real
device run produced — `EXPO_PUBLIC_API_URL` was not exported in the shell that
started the dev server, the default was inlined into the bundle, and the app
spent its life politely asking itself for the venue.

So `lib/api.ts` derives the default instead of assuming one. A development
build already knows the machine it downloaded its JavaScript from —
`Constants.expoConfig.hostUri`, which Expo populates only under `@expo/cli` —
and the backend is almost always that host on port 8000. `EXPO_PUBLIC_API_URL`
still wins where the two are different machines, and it is still inlined by
Metro at bundle time, so it must be set in the shell running `expo start`, not
in `eas.json`. The staleness banner also prints the base URL while offline: a
venue network fails at the wrong address far more often than at no signal, and
"Offline" on its own is a dead end for whoever has to fix it.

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
- **The map has no map.** A string scan of the exported Android bundle finds
  zero occurrences of `react-native-maps`, `RNMapsAirModule`, `AirGoogleMap`,
  `googleMaps`, `maps.googleapis`, `MapView`, `Polyline`, `maplibre` or
  `mapbox`, and no tile host anywhere in it. The package is gone from
  `package.json`; the resolved Expo config carries no `android.config`, and the
  merged `AndroidManifest.xml` has no `com.google.android.geo.API_KEY`
  meta-data — so there is no key to supply and nothing to rebuild for.
- **The plan's projection.** `lib/venue-map.ts` was run under Node against the
  real `mela-ground.twin.json` at four container sizes (a full-screen phone,
  the Route screen's inline card, a landscape sliver, and a degenerate 40×40
  box). At every size: every zone lands inside its container, px-per-metre is
  identical on both axes, no zone is drawn below the minimum symbol size, and
  no outline is thick enough to swallow its own fill. Every zone centre matches
  the backend's `zone_centroid_m` to sub-millimetre — which is how the closed
  ring's repeated vertex was caught: averaging the raw polygon counted one
  corner twice and pulled each centre 11–18 m toward its south-west corner, so
  every route line on the old map was drawn between the wrong points.
- `tests/test_twin.py` asserts the invariant the plan depends on: every zone
  polygon is a closed, four-cornered, axis-aligned rectangle, so drawing a zone
  as its bounding box is exact rather than approximate.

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
- **On-device rendering.** No screen has been painted by React Native here.
  The venue plan's *geometry* is verified exactly (above) and its styling was
  reproduced as SVG to be looked at, but "the projection is right and the
  bundle resolves" is not "the phone drew it".
- There are **no tests on the mobile side** — the project has never had a
  React Native test runner, and Phase 7 did not add one. The one mobile
  invariant that could be tested from the existing suite is, in
  `tests/test_twin.py`.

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
