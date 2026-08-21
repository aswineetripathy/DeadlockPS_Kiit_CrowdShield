# CrowdShield — Technology choices & assumptions

> Deliverable 8.3. Every row states the choice, the reason, and **what it
> cost** — a decision record with only upsides is a sales sheet, not an
> engineering document.

---

## 1. The one decision everything else hangs off

**Every sensor emits the identical `Observation` into
`POST /v1/observations`, and nothing downstream knows which lane produced it.**

That is not a style preference. Running two real sensing lanes solo in five
days was the single biggest schedule risk in the plan (PRD §2.2), and this is
the only reason it was affordable: it turns "build two systems" into "build one
system and three thin adapters" of roughly 200 lines each.

It bought three things that showed up later:

- **A cut-ladder that actually works.** Any lane can be dropped without
  touching fusion, risk or alerting. It was never needed, but it was real.
- **The corroboration gate is free.** "≥2 modalities agree" is a property of
  the fused state, not a special case per sensor pair.
- **The simulator is a first-class sensor.** Lane C goes through the same door,
  so the demo exercises the production path rather than a test harness.

The cost is a schema that has to be the union of what three very different
sensors can say, which is why `Observation` carries optional fields many
producers leave empty, and why `fusion.py` has to reason about which fields are
present rather than trusting all of them.

---

## 2. Stack

| Layer | Choice | Why | What it cost |
|---|---|---|---|
| **Core API** | Python (`requires-python >=3.11`; built and tested on 3.14) · FastAPI · Uvicorn · Pydantic v2 | The risk engine is numeric and the CV lane is Python-native. One language across both avoids a service boundary a solo builder has to maintain | Python's concurrency story. The tick loop and the WS hub share one event loop, and a slow AI call would block it — so every AI call site is `async` and nothing in the safety path awaits one |
| **Numerics** | NumPy, NetworkX | The CTM and the pressure maths are a few hundred lines of NumPy. NetworkX gives the twin graph and A* for free, with an admissible heuristic we could test against exhaustive search | NetworkX is not fast. At 14 zones that is irrelevant; at 10,000 it would not be, and `routing.py` says so |
| **Realtime** | FastAPI WebSocket hub, one broadcast per tick | One connection carries zone state, alerts, incidents, actions, recommendations, broadcasts, tasks and sim control. No broker to run | No delivery guarantee and no replay. A client that misses a frame waits for the next tick — acceptable at 2 s, and the portal is built to render from whole snapshots rather than deltas for exactly this reason |
| **Storage** | In-process ring buffer + JSON twin; SQLite on the phone | Zero ops for a five-day build. Nothing in the demo outlives the process | **This is the deviation with the most consequences.** PRD §3.2 said SQLModel + SQLite server-side. Restarting the API loses history and the ledger. The swap is `store.py` plus a connection string, and it is documented rather than half-built — a half-migrated persistence layer on Day 5 is worse than an honest in-memory one |
| **Vision** | OpenCV + Ultralytics YOLO11n, separate process | YOLO for the count, Farnebäck dense optical flow for the velocity field. Both CPU-real-time at 640 px, both classical enough to cite | YOLO undercounts in dense crowds. Handled rather than hidden: above a saturation density the count's *confidence* drops and flow carries the zone (`config.yaml: vision.saturation_density_pm2`) |
| **Portal** | Vite + React + TypeScript + Tailwind + MapLibre GL JS | Vite starts faster than Next for a client-only app; MapLibre needs no API token, which matters when the alternative bills you to draw polygons | One 1.6 MB JS bundle. Fine for a control-room browser on a LAN, not fine for a phone — which is one reason the phone is a native app and not a web view |
| **Mobile** | Expo SDK 57 · expo-router · **no map library** | One codebase, QR distribution for judges, `expo-location`/`-sensors`/`-notifications`/`-sqlite` all first-party | See §3 — this is the biggest single change from the PRD |
| **AI** | Anthropic Messages API (`claude-opus-5`) behind a provider seam, with OpenRouter as an alternative | Real tool use, structured multilingual output, streaming | The seam is ~150 lines that would not exist with one provider. It earned itself the moment there was no Anthropic key in the build environment |
| **Voice** | Web Speech API | Browser-native, zero infra, zero cost, zero latency, and it covers the "voice-enabled command centre" bonus outright | Chrome-family only, and the recogniser is cloud-backed in Chrome — stated in the demo rather than glossed |
| **Config** | One `config.yaml`, 228 lines, loaded by `config.py` | Every calibration constant an operator might tune lives in one file. Judges notice hardcoded magic numbers, and so does anyone who has to deploy this at a second venue | A schema to keep in sync, and a test that walks it structurally to make sure no credential is ever added to it |

---

## 3. The three decisions that changed during the build

Stated plainly because the PRD is the contract and silent drift from it is not
a virtue.

### 3.1 The phone draws the venue itself — no map library

**PRD said:** `react-native-maps`.
**Built:** the venue drawn from the twin's own geometry into positioned views.

On Android `react-native-maps` *is* the Google Maps SDK. It refuses to
initialise without an API key and throws `IllegalStateException` from native
during view attachment, where no JavaScript error boundary can reach it. So the
app carried a hard dependency on a billed Google Cloud project, a native
rebuild, and a live tile server — in order to draw fourteen rectangles whose
coordinates it already had.

`lib/venue-map.ts` projects the twin with the same equirectangular constants
`scripts/gen_twin.py` generated it with and `app/twin.py::to_local_m` inverts,
using the twin's own `origin_lat`. What that buys:

1. **The airplane-mode map is true by construction.** With tiles it is a
   promise about somebody's cache; with a drawn plan there is nothing to fetch.
2. No API key, no billing, no third-party account.
3. No native module — so it runs in Expo Go, and the app now owns exactly one
   lazily-loaded native dependency (`lib/notify.ts`) instead of two.

**What it cost:** no satellite or street imagery under the venue, and no pan or
zoom. At venue scale neither was ever the answer to "where do I go".

This was not improvisation: PRD §17 R7 named this exact fallback — *"SVG venue
map instead of a map SDK"* — before Day 1.

### 3.2 Notifications are local, not push

**PRD said:** Expo Push.
**Built:** local notifications raised on the device.

The claim being made is *location-scoped, so people are not alarmed about zones
they are nowhere near* — and that is decided on the device either way, because
the device is the only thing that knows where it is. **The server never learns
who to notify, because it never learns where anyone is.** A remote push would
add delivery while the app is closed, and would need a token registry: a
deployment task, not a design one. `notifyZoneAlerts` keeps its signature.

### 3.3 The AI layer got a provider seam

**PRD said:** Anthropic SDK.
**Built:** a provider interface with Anthropic and OpenRouter behind it.

Written for Anthropic, but the build environment had no Anthropic key. Rather
than ship an AI layer nobody had ever seen make a real call, the four call
sites were put behind `ai/client.py` and run live against OpenRouter. The
consequence is documented honestly in `AI_LAYER.md` §3: **no free model tested
does both of this layer's jobs** — the default calls tools well and hard-fails
strict structured output — so live multilingual broadcast needs an Anthropic
key, and the code says so with a 503 that names the variable.

---

## 4. Assumptions

Carried from PRD §2.1, with what actually happened to each.

| # | Assumption | Outcome |
|---|---|---|
| A1 | Solo builder, ~55 hours | Held. Every phase gate passed; no cut-line was used |
| A2 | Judges evaluate a demo + code, not a field deployment | Held. Production hardening is explicitly out of scope (§5) |
| A3 | "Reporting portal" is satisfied by Command, which has **both** a live view and a Reports/analytics section | Both built, to remove the ambiguity rather than argue it |
| A4 | No real venue CCTV — the CV lane runs against pre-recorded video treated as a live feed | Held, and architecturally identical: the adapter consumes frames |
| A5 | No real crowd of 40,000 phones — real devices prove the path, a synthetic swarm supplies volume | Held. The code path is the same for both |
| A6 | Anthropic API access available | **Did not hold.** See §3.3 |
| A7 | Venue fictional but realistic — a temple-festival ground | Held. 14 zones at 20.2961°N, 85.8412°E, generated from a script rather than hand-drawn, so its geometry is checkable |

---

## 5. Explicitly not built

Naming these earns credibility; hiding them loses it.

- Production CCTV integration at venue scale — RTSP fleet management, GPU cluster
- A trained deep-learning forecast model. The forecasting is analytic and
  physical, and `RISK_MODEL.md` §9 says exactly where each constant came from
- Multi-tenant / multi-venue administration
- Production auth and RBAC — the demo has no login
- Native app-store builds — Expo Go / EAS is the distribution for judging
- Real SMS/IVR gateway integration — designed, stubbed, not connected
- Crowd-counting accuracy benchmarking against ground truth — we calibrate, we
  do not benchmark, and we do not claim to
- Server-side persistence across a restart (§2, Storage)

---

## 6. Why the risk model is hand-set and not learned

This is the choice most likely to be challenged, so it is worth stating
directly.

There is no labelled stampede dataset. A learned model would have had to be
fitted to **our own simulator**, which would make the evaluation circular: the
model would score well on the thing that generated its training data and mean
nothing about a real crowd. So the weights are set from published crowd-safety
literature — Helbing's crowd pressure `P = ρ·Var(v)` and its ~0.02 s⁻²
turbulence onset, Daganzo's Cell Transmission Model, Fruin's Level of Service
density bands — and every departure from those sources is listed in
`RISK_MODEL.md` §9 with its reasoning.

The honest framing for the roadmap: a **learned residual** on top of the
analytic score, trained on accumulated real deployments, is the right next
step. It is not something to fake in five days.

---

## 7. What running it requires

Python 3.11 or newer (developed on 3.14) and Node 20 or newer (developed on 22). No GPU, no database server, no message broker, no
cloud account, and no API key for anything in the safety path. The whole system
runs on one laptop CPU, which is the point: the venues that need this most are
the ones that cannot buy hardware.

See the root [`README.md`](../README.md) for the run instructions and
[`ARCHITECTURE.md`](ARCHITECTURE.md) for what talks to what.
