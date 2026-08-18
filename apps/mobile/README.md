# CrowdShield Companion

The citizen/marshal mobile app. Expo + React Native + TypeScript + expo-router.

Phase 0 scope: fetches the venue twin, renders zone polygons on a live map,
and polls `/v1/state` every 2s to color them by density. Visitor/marshal
roles, safe routing, offline mode, and the phone-mesh sensing lane are later
phases — see `docs/PRD.md` §10.

## Run

```sh
npm install
cp .env.example .env    # see the note inside about localhost vs. LAN IP
npx expo start
```

Scan the QR code with Expo Go, or press `i`/`a` for a simulator/emulator.
Requires `apps/api` running — see its README.

**Real device vs. simulator:** a physical phone is a separate device from
your dev machine, so `localhost` in `EXPO_PUBLIC_API_URL` means the phone
itself, not your laptop. Set it to your laptop's LAN IP for real-device
testing (simulators/emulators can keep `localhost`).

## Structure

- `app/_layout.tsx`, `app/index.tsx` — expo-router root layout and the one
  screen built so far (venue map)
- `lib/types.ts`, `lib/risk.ts` — hand-kept mirrors of the same files in
  `apps/dashboard/src/` (no shared package for a 5-day solo build — see the
  comment at the top of each for what "kept in sync" means here)
- `lib/api.ts` — REST client; polls rather than using the WS stream, per the
  Phase 0 task list (`docs/PRD.md` task 0.6)

## What's verified vs. not

Verified: TypeScript compiles clean, `expo-doctor` passes all 21 checks, and
`npx expo export` succeeds for both iOS and Android (1000+ modules resolved,
no bundling errors). **Not verified**: actual on-device/simulator rendering —
this sandbox has no iOS/Android simulator available. Test on a real device
via Expo Go before relying on the map rendering correctly.

Android's default map provider (Google Maps via `react-native-maps`) may show
a "for development purposes only" watermark without an API key — add one to
`app.json`'s `android.config.googleMaps.apiKey` before Phase 8 packaging if
that matters for the demo video.
