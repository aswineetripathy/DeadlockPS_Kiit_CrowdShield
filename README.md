# CrowdShield

AI-powered early warning system for preventing crowd stampedes — TechNova
Season 3, Round 2. Full product spec, phase plan, and design rationale:
**[`docs/PRD.md`](docs/PRD.md)**.

## Status

**Phases 0–8 complete**, bar one deliverable — foundations, the digital twin
and crowd simulator, the risk engine with alerting, multi-modal sensing and
fusion, the command portal, the counterfactual intervention engine, the AI
layer, the Companion app with privacy hardening, and the submission
deliverables.

**Outstanding: the demo video**, which needs a screen recorder and a voice.
Everything it depends on is built and running, and
[`docs/DEMO_SCRIPT.md`](docs/DEMO_SCRIPT.md) is the shot-by-shot script with
the command that produces each beat and the real number that will be on
screen. [`docs/SUBMISSION.md`](docs/SUBMISSION.md) marks the whole Definition
of Done, including the rows that are not ticked.

The AI layer runs on either of two providers, chosen by environment:

```sh
AI_PROVIDER=openrouter  OPENROUTER_API_KEY=...   # free models, no subscription
AI_PROVIDER=anthropic   ANTHROPIC_API_KEY=...
```

Without either the server starts, says so on `GET /v1/ai/status`, shows **AI
off** in the portal header, and every other capability is unaffected —
incident reports still cluster, by zone and category rather than by reading
the text. The OpenRouter path **has** been run against a live key — a real
copilot turn, real tool calls against real state, and a proposal carrying the
literal request an Approve click sends. The Anthropic path has not, and no
free model tested honours strict structured output reliably;
`docs/AI_LAYER.md` §3 and §9 set out exactly what that does and does not leave
verified.

## What's here and working right now

- A 14-zone venue graph (`data/venue/mela-ground.twin.json`) built around a
  deliberate cut-vertex — the East Corridor — so a scripted barricade closure
  genuinely traps a crowd rather than just tripping a scenario flag
- A Cell Transmission Model simulator that reproduces the PRD's scripted
  scenario: an evening darshan surge, a corridor closure at t=21min, and the
  resulting compression, verified to reach jam density by t≈40min with the
  upstream zone backing up in cascade — all emergent from the flow physics,
  not scripted
- A FastAPI backend serving the twin, streaming live scored zone state and
  alerts over WebSocket, and exposing simulator transport control
  (play/pause/seek/speed). Seeking replays every tick through the full
  pipeline — all three sensing lanes included — rather than fast-forwarding
  the physics alone, so scrubbing to a moment lands on exactly the state a
  live run reaches, open alerts and all. That fidelity is the whole cost:
  **~2.5 s per simulated minute** (53 s to the crush at t=21.5, 122 s for the
  full 45), because every tick renders and re-analyses a camera frame, and
  dense optical flow is 49 ms of it. The seek runs off the event loop, so the
  portal stays live and shows `seeking…` while it works. Replaying the sim
  lane alone — `python scripts/replay.py`, no vision, no mesh — is ~3.4 s for
  the whole scenario
- A risk engine that scores crush risk from crowd *physics* rather than
  headcount — Helbing's crowd pressure `P = ρ·σ²ᵥ` at its centre — and returns
  a factor decomposition with every score, so no operator is shown a number
  they cannot interrogate
- Time-To-Critical from two estimators running in parallel: trend
  extrapolation, and a causal one that propagates the crowd forward through
  the twin's own graph and capacities. The second is what buys the lead time
- A three-gate alert filter (persistence · corroboration · hysteresis) and the
  alert lifecycle, streaming over the same WebSocket
- Three sensing lanes — phone mesh, vision edge, simulator — all emitting the
  *same* `Observation` through the same door, fused per zone by confidence,
  coverage and staleness. No sensor-specific branch exists inside the risk
  engine, which is the architectural bet the whole plan rests on
- A privacy gate every mesh report passes through before it becomes visible:
  on-device zoning (no coordinate is accepted by the API at all), k-anonymity
  suppression at k=5, Laplace DP at ε=1.0, and rotating ephemeral IDs
- An append-only, SHA-256 hash-chained audit ledger with a `verify` walk, and
  a citizen/marshal incident record with its status workflow
- A seven-view command portal (Vite/React/MapLibre): a live map with five
  toggleable layers, a CRS-ranked risk board, a zone drill-down carrying the
  actual-vs-forecast pressure curve and the driver decomposition, alert cards,
  a unified live feed, plus a Twin/What-if planning sandbox, Analytics,
  Incidents, Reports, Audit and Privacy
- A counterfactual intervention engine that, when an alert opens, enumerates
  every action the venue's *current* configuration permits, runs each one
  forward through the same physics that raised the warning, and ranks them by
  what they are predicted to do — 23 counterfactuals in 0.21 s. Approve one
  and the twin reconfigures, marshals are dispatched, the affected zones are
  broadcast to, the ledger records who decided what, and the observed curve is
  drawn over the promised one
- Risk-weighted A* routing where a leg costs exposure rather than distance, so
  the safest way out is not the shortest one — returned with the shortest
  route beside it and the name of the zone it declined to use
- A pluggable AI provider — Anthropic or a free OpenRouter model — behind one
  three-method seam, so switching is an environment variable and changes no
  tool contract, no proposal gate, and nothing the deterministic engines can
  see
- A command copilot with six real tools over live state, push-to-talk voice
  in and spoken replies out, and a visible tool-call trace — so an audience
  can watch it read the venue rather than take its word for the numbers. It
  cannot act: its state-changing tools return a proposal carrying the exact
  request an operator's Approve click will send
- Announcements generated in eight languages across three channels
  (announcement, SMS/IVR, PA script), with panic-avoidance as a prompt
  requirement and a checker for the rules that matter — and an operator
  between every draft and the crowd
- Citizen reports normalised and clustered: twelve reports of one thing become
  one incident with corroboration count twelve, and a corroborated surge
  reaches the risk engine as a `manual` observation carrying **only** a jostle
  fraction, because a crowd cannot report its own density
- After-action reports written from the record — timeline, sensor evidence,
  decisions, and whether each intervention's prediction held up
- A companion phone app (Expo/React Native) in **two roles and eight
  languages**: a visitor gets their zone's status, the venue map, a
  risk-weighted way out *with the reason it is not the shortest*, zone-scoped
  alerts, and a one-tap report that is auto zone-tagged and queues offline; a
  marshal gets a task inbox with forward-only status, a zone brief led by
  **upstream pressure** ("15,983 people will reach you in 1.5 min"), and a
  roster that shows which hot zones have nobody in them
- A consent screen with two equally-weighted buttons where "Alerts only" is
  genuinely fully functional — the phone keeps resolving its own zone, so
  alerts, the map and the route out all keep working, and only transmission
  stops. That required splitting the sensing pipeline at the privacy boundary
  rather than gating the whole of it
- Degraded mode: the twin, zone states and the last scored safe route are
  cached in SQLite, so with no network the map still draws, the zone still
  resolves and a route still displays — under an honest "last updated" banner
  — while incident reports queue locally and flush on the next good poll

**What it measurably does** (reproduce with `python scripts/replay.py`, and
`--intervene Z05@21.5` for the last two rows; written up in
[`docs/RISK_MODEL.md`](docs/RISK_MODEL.md) and
[`docs/INTERVENTIONS.md`](docs/INTERVENTIONS.md)):

| | |
|---|---|
| Alert on `darshan-surge` | opens **13 s** after the barricade collapses, while the corridor is still green |
| Warning before crush conditions | **8.6 min** (PRD target: 8–10) |
| False alarms over 2 h of `busy-but-safe` | **0** — at a sustained 4 p/m², where a density threshold alarms for 90 minutes |
| Tick latency (fuse + risk + gate, 14 zones) | mean **2.3 ms** (budget: 500 ms) |
| Counterfactual sweep (23 candidates, 15 min horizon) | **0.21 s** (budget: 3 s) |
| Acting on the top-ranked option at t=21.5 | Z05 peaks at **CRS 3.2** instead of **80.8**, and **never reaches Orange** |
| Vision worker throughput | **12.9 FPS** at 640×480 on CPU (target: ≥10) |
| Zones under ≥2-modality corroboration | **5** (target: ≥3) |

462 backend tests pass, with one skipped that needs AI credentials
(`apps/api/tests/`); the dashboard type-checks, lints
and production-builds clean; the mobile app type-checks clean and passes all
21 `expo-doctor` checks.

## Run it

Three processes, three terminals:

```sh
# 1. Backend
cd apps/api
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000   # 0.0.0.0, or a phone cannot reach it

# 2. Dashboard
cd apps/dashboard
npm install
npm run dev   # http://localhost:5173

# 3. Mobile (optional — needs a phone with Expo Go, or a simulator)
cd apps/mobile
npm install
npx expo start          # finds the backend on this machine; see .env.example
```

Open the dashboard, hit play. Each app's own README has more detail, and
**[`INSTRUCTIONS.txt`](INSTRUCTIONS.txt)** is the long form of the above:
every step verified end to end, what each one should print, how to drive the
simulation, the phone-on-the-same-Wi-Fi checklist, and a troubleshooting
section for the things that actually go wrong.

## Layout

```
apps/
  api/         FastAPI backend — twin, simulator, fusion, risk, interventions, AI
  dashboard/   Command portal — Vite + React + MapLibre
  mobile/      Companion app — Expo + React Native
data/
  venue/       Generated venue graph (apps/api/scripts/gen_twin.py)
  scenarios/   Scripted CTM scenarios — the surge, and the benign control run
  calib/       Camera homography for the vision lane
docs/
  PRD.md                     The build contract — read this first
  ARCHITECTURE.md            The architecture diagram, the module map, the tick
  TECH_CHOICES.md            Every stack decision, and what each one cost
  PRIVACY_AND_COMPLIANCE.md  Controls matrix, DPDP mapping, checks you can run
  API.md                     HTTP + WebSocket reference, generated from OpenAPI
  RISK_MODEL.md              How risk is scored, how it's calibrated
  INTERVENTIONS.md           What the engine recommends, and what it proves
  AI_LAYER.md                The copilot, broadcasts — and what isn't verified
  COMPANION.md               The phone app, its privacy boundary, offline mode
  DEMO_SCRIPT.md             The demo video, shot by shot
  SUBMISSION.md              Definition of Done, marked honestly
  deck/index.html            The pitch deck — 10 slides, prints to PDF
config.yaml       Every calibration constant in the system (PRD Appendix B)
INSTRUCTIONS.txt  Step-by-step manual start, verification and troubleshooting
```

**Start here:** [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) for what talks to
what, [`docs/SUBMISSION.md`](docs/SUBMISSION.md) for what is done and what is
not.

## Honesty notes

Twelve real bugs found and fixed so far, documented in `apps/api/README.md`
rather than swept under the rug — including one in Phase 1's emitted velocity
variance that would have quietly collapsed the risk model into a density
threshold, one that kept an alert open over a crush an approved intervention
had already prevented, and four that only a browser could find: a chart that
drew nothing, a forecast line that vanished the moment a counterfactual was
previewed over it, a map that stopped resizing exactly when an alert
appeared, and a map that came up blank about one load in two — style loaded,
source loaded, all fourteen features answering `queryRenderedFeatures`, and
not one frame ever painted.

The last three found in a single pass over the running system are worth
naming, because two of them were in the demo's own control surface. A seek
ran its ~50 s replay directly on the event loop, so the portal froze solid
for the whole scrub — `/healthz` timed out — which is the opposite of what
`/v1/sim/control` exists for. The tick loop slept a full interval *after*
each tick instead of pacing against a deadline, so the transport bar showed
a speed the simulator was not running at: 8× measured 5×, 16× measured 9×.
Both are fixed and measured; the third is the blank map above.

The risk model's weights are **hand-set from published crowd-safety
literature, not learned.** With no labelled stampede dataset, a learned model
would have been fitted to our own simulator, which is circular. Phase 2
departs from the PRD in three places — one calibration constant, the
simulator's velocity-fluctuation model, and two additive fields on the
`Observation` contract. Each deviation and its reasoning is in
`docs/RISK_MODEL.md` §9, alongside the model's known limitations in §10.

The intervention engine's effect coefficients for marshals and broadcasts
(+12% throughput, −10% arrivals) are estimates from crowd-management practice,
not measurements, and every surface that shows them says so. Its ranking
horizon is 15 minutes against a 45-minute scenario, which is visible in the
results: the top two options score within 0.003 of each other, and the one the
engine ranks second is the better choice over the full run. That, and five
other limitations, are in `docs/INTERVENTIONS.md` §7.

**The copilot has been run live; structured output has not survived one.**
Against a real OpenRouter key, one operator turn produced three real `200`s, a
`get_zone_state` returning the backend's numbers to the digit, and a
`dispatch_marshals` proposal carrying `/v1/tasks` and a body that validates
against the endpoint's own schema — with `/v1/tasks` byte-identical either
side of the turn. The structured-output path (broadcast generation, incident
normalisation) failed against every free model tested, in different ways;
§3 of `docs/AI_LAYER.md` has the measured matrix. The system degrades the way
it was built to — a 503 with a reason, and clustering that falls back to the
heuristic and says so — but multilingual broadcast generation needs an
Anthropic key to demonstrate. Everything else is covered by the suite, which
drives the real streaming parser, tool loop and error handling through a mock
transport rather than faking a layer higher. What is still unverified is
spelled out in `docs/AI_LAYER.md` §9 rather than left for someone to
discover.

The safety system does not depend on any of it: the risk engine, the alert
gate and the intervention engine import nothing from `app/ai/`, no simulation
tick makes a model call, and the scored scenario is byte-identical with a
working provider, a broken one, or none — all three asserted in
`tests/test_ai_providers.py`.

The dashboard has been driven end to end in a real browser — seek to the
crush, read the alert, preview a counterfactual, approve it, watch the alert
clear and the observed curve land against the promised one — and every view
was opened. It has **no automated frontend tests**: the four rendering bugs
above were found by looking, and would be found by looking again. The blank
map is the clearest argument for that harness — it survived a full
browser pass, a production build, `tsc`, and `oxlint`, because every check
the project runs was checking whether the state was right, and the state
*was* right. Only a pair of eyes on a canvas caught that the pixels were
missing. That is the honest state of it, and a test harness is a Phase 8
decision, not a claim to make now.

**Notifications need a development build; everything else in the app runs in
Expo Go.** A physical Android test found why: `expo-notifications` dropped
Android notification support from Expo Go in SDK 53, and its handler module
calls `requireNativeModule` while its own body evaluates — so a static import
threw, `app/_layout.tsx` never finished evaluating, and expo-router reported
"missing the required default export" about a file whose default export is
right there. It is now loaded lazily (`import type` for the types, a guarded
`require` for the runtime) behind one owning module, with the capability
entirely intact on a development build — no stub, no substitute.

`react-native-maps` did the same thing at import, and being a *third-party*
native module it is not in the Expo Go client at all. That one is not lazily
loaded — it is **gone**. On Android it renders through the Google Maps SDK,
which needs a billed API key, a native rebuild and a live tile server in order
to draw fourteen rectangles the app already had the coordinates for. The
Companion now draws the venue as a plan from the twin's own geometry, in
positioned views, with no map library and nothing to fetch — which is what
makes the airplane-mode map a property of the code rather than a hope about a
tile cache. A startup-surface audit (29 modules, 13 packages) asserts that no
third-party native module is imported eagerly, and a string scan of the
exported bundle finds no map SDK and no tile host in it.
`docs/COMPANION.md` §5 has the diagnosis and §8 says which runtime each Phase 7
test belongs on.

Short of that build, the app type-checks clean, bundles clean for Android
through Metro, passes 21/21 `expo-doctor` checks, and `expo prebuild` produces
a valid native project with the right applicationId and permissions — but no
screen has rendered, no notification has fired and no camera has opened here.
The venue plan's projection is checked in Node against the real twin and the
backend's own `zone_centroid_m`, which is a proof about the geometry and not
about the pixels.
Phase 7's exit gate is specifically an on-device, airplane-mode test, and it
has not been run. The offline logic it exercises is
written and reviewable (`lib/db.ts`, and the cache-first reads and queue flush
in `lib/app-state.tsx`); written and reviewable is not the same as run.
`docs/COMPANION.md` §8 is the full list.
