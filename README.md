# CrowdShield

AI-powered early warning system for preventing crowd stampedes — TechNova
Season 3, Round 2. Full product spec, phase plan, and design rationale:
**[`docs/PRD.md`](docs/PRD.md)**.

## Status

**Phase 0 (foundations) + Phase 1 (digital twin & crowd simulator) complete.**
Phases 2–8 (risk engine, sensing lanes, command portal, interventions, AI
layer, mobile completion, deliverables) are not started — see the phase plan
in the PRD for what's next.

## What's here and working right now

- A 14-zone venue graph (`data/venue/mela-ground.twin.json`) built around a
  deliberate cut-vertex — the East Corridor — so a scripted barricade closure
  genuinely traps a crowd rather than just tripping a scenario flag
- A Cell Transmission Model simulator that reproduces the PRD's scripted
  scenario: an evening darshan surge, a corridor closure at t=21min, and the
  resulting compression, verified to reach jam density by t≈40min with the
  upstream zone backing up in cascade — all emergent from the flow physics,
  not scripted
- A FastAPI backend serving the twin, streaming live fused zone state over
  WebSocket, and exposing simulator transport control (play/pause/seek/speed)
  that can jump to any point in the 45-minute scenario in under 50ms
- A dashboard (Vite/React/MapLibre) rendering the live venue map, colored by
  density, with a particle overlay showing the flow field and a transport bar
- A mobile app skeleton (Expo/React Native) fetching the twin and polling
  live state to color the same zones on a phone

18 backend tests pass (`apps/api/tests/`); the dashboard type-checks and
production-builds clean; the mobile app type-checks clean, passes all 21
`expo-doctor` checks, and bundles successfully for both iOS and Android.

## Run it

Three processes, three terminals:

```sh
# 1. Backend
cd apps/api
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000

# 2. Dashboard
cd apps/dashboard
npm install
npm run dev   # http://localhost:5173

# 3. Mobile (optional — needs a phone with Expo Go, or a simulator)
cd apps/mobile
npm install
cp .env.example .env
npx expo start
```

Open the dashboard, hit play. Each app's own README has more detail.

## Layout

```
apps/
  api/         FastAPI backend — twin, simulator, (later) risk engine, AI layer
  dashboard/   Command portal — Vite + React + MapLibre
  mobile/      Companion app — Expo + React Native
data/
  venue/       Generated venue graph (apps/api/scripts/gen_twin.py)
  scenarios/   Scripted CTM scenarios
docs/
  PRD.md       The build contract — read this first
```

## Honesty notes

Two real bugs were found and fixed during Phase 1 (a missing route that let
population accumulate without bound at the Sanctum, and a simulator reset
that didn't undo scenario-mutated twin state) — documented in
`apps/api/README.md` rather than swept under the rug. The mobile app's map
rendering is verified by clean bundling, not by an actual on-device
screenshot — there's no iOS/Android simulator in this environment; that
needs a real-device check before Phase 8.
