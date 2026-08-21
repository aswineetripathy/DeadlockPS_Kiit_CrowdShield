# CrowdShield Companion

The citizen and marshal mobile app. Expo SDK 57 + React Native + TypeScript +
expo-router. PRD §10; the full write-up is
[`docs/COMPANION.md`](../../docs/COMPANION.md).

Visitor: your zone's status in your language, the venue map risk-coloured, a
risk-weighted safe route out *with the reason it is not the shortest*, alerts,
and a report form with an offline queue. Marshal: a task inbox with status
transitions, a zone brief with upstream pressure, and the roster. Plus the
consent flow, a privacy screen, eight languages, and a degraded mode that
works with no network at all.

## Run

```sh
npm install
npx expo start
```

Scan the QR with Expo Go, or press `i` / `a` for a simulator or emulator.
Needs `apps/api` running — see its README.

You should not need to configure the API URL. With `EXPO_PUBLIC_API_URL`
unset, the app takes the host from the dev server it downloaded its bundle
from and assumes the backend is that machine on port 8000. Set the variable
(see `.env.example`) only when the backend is on a different machine, or for a
release build, where there is no dev server to ask.

**Everything runs in Expo Go except notifications**, which need a development
build — `expo-notifications` dropped Expo Go support for Android in SDK 53.
`npm run start:go` and `npm run start:dev` pick a runtime explicitly;
`docs/COMPANION.md` §8 says which test belongs on which.

## Structure

- `app/` — expo-router routes: `(visitor)` and `(marshal)` groups, plus the
  consent, privacy, settings and escalate screens
- `components/venue-map.tsx` — the venue drawn as a plan from the twin's own
  geometry. **No map library, no basemap, no tiles, no API key**, which is
  what makes §10.3's airplane-mode map true by construction
- `lib/app-state.tsx` — the single source of "what this phone knows": one
  poll, one cache, one answer
- `lib/db.ts` — the SQLite cache and the offline report queue
- `lib/mesh.ts`, `lib/geo.ts` — the phone-mesh sensing lane (PRD §5.2):
  on-device zoning and motion classification, zone-level reports only
- `lib/notify.ts` — the one module that owns a native dependency, loaded
  lazily so Expo Go launches (`docs/COMPANION.md` §5)
- `lib/types.ts`, `lib/risk.ts`, `lib/i18n.ts` — hand-kept mirrors of the same
  files in `apps/dashboard/src/` (no shared package for a 5-day solo build)

## What is verified, and what is not

Verified here: `npx tsc --noEmit` clean, `npx expo export --platform android`
bundles clean, `npx expo-doctor` 21/21, the Expo config resolves, and the
venue plan's projection is checked against the twin and the backend's own
`to_local_m` / `zone_centroid_m`.

Not verified here: on-device rendering, notification delivery, the camera
path, and Phase 7's exit gate itself, which is an on-device airplane-mode
test. There is no React Native test runner in this project.
`docs/COMPANION.md` §9 is the full account.
