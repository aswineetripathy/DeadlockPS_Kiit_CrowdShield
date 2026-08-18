# CrowdShield — Product Requirements Document

**An AI-Powered Early Warning System for Preventing Crowd Stampedes**

| Field | Value |
|---|---|
| Event | TechNova Championship, Season 3 — Round 2 (Grand Master) |
| Problem Statement | PS-01 · CrowdShield |
| Document version | 1.0 |
| Date | 18 August 2026 |
| Author | Aswinee Tripathy |
| Build window | **5 days** |
| Team | **Solo** |
| Status | Approved for build |

---

## 0. How to read this document

This is a **build contract, not a vision doc.** Every phase has a hard time-box, a
binary exit gate, and a pre-agreed cut-line. If a phase misses its gate, you cut to
the cut-line and move on — you do not extend the phase. The schedule has no slack by
design; the slack lives in the cut-lines.

Three rules govern the whole build:

1. **Mandatory deliverables ship first.** A missing deliverable is *disqualification*,
   which outranks every quality concern. The mobile app and the portal both exist in
   skeleton form by the end of Day 1 and only ever get better.
2. **The repo is demo-able every single night.** Never end a day with a broken `main`.
3. **Documentation debt is paid daily.** Each phase ends by appending to `docs/`.
   Day 5 assembles; it does not author from scratch.

---

## 1. Executive summary

### 1.1 The problem

India recorded **120+ stampede deaths in 2024 and 110+ in 2025**. Crowd management today
is *reactive*: CCTV walls, manual supervision, barricades, and PA announcements all
respond to an event that has already begun. By the time a human operator notices
abnormal behaviour on a monitor, the crush is already forming.

The physics is unforgiving. A crowd does not become lethal because it is large — it
becomes lethal when **density and compressive flow coincide**. That state develops over
5–15 minutes and is measurable. It is simply not measurable *by a human watching 60
monitors*.

### 1.2 The product

**CrowdShield** turns crowd management from reactive monitoring into **predictive public
safety**, using infrastructure that already exists at every venue in India: the phones in
people's pockets and whatever cameras are already on site.

Three surfaces, one brain:

| Surface | Name | User | Purpose |
|---|---|---|---|
| Web | **CrowdShield Command** | District admin, event control room, police | Live twin, risk forecasting, intervention simulation, incident reporting portal |
| Mobile | **CrowdShield Companion** | Visitors & field marshals | Multilingual alerts, safest-route guidance, incident reporting, task dispatch |
| Service | **CrowdShield Core** | — | Sensor fusion, risk engine, digital twin, AI copilot |

### 1.3 The one-sentence pitch

> CrowdShield predicts crowd crush **8–10 minutes before it happens** by fusing anonymous
> phone-mesh signals with existing CCTV, then simulates every available intervention on a
> live digital twin so authorities can see *which action actually works* — before they take it.

### 1.4 What makes this different

Most entries will build **density detection → threshold → alert**. That is a commodity
pipeline and it is the wrong model of the problem. CrowdShield differs on five axes:

| # | Differentiator | Why it matters |
|---|---|---|
| **D1** | **Phones are the sensor network** — no new hardware, no cameras required | Directly answers "low-cost, minimum hardware dependencies". Deployable at a village mela, not just a stadium. |
| **D2** | **Pressure, not headcount** — models Helbing crowd pressure `P = ρ·Var(v)` and flow divergence `∇·v` | Nobody dies from density alone. They die from *compression + counterflow*. This is the actual physics of a crush. |
| **D3** | **Counterfactual intervention engine** — simulates every candidate action on the twin and ranks by predicted impact | Moves from *predictive* to *prescriptive*. The operator sees "Open Gate 4 → peak pressure −41%, +6 min lead time" **before** deciding. |
| **D4** | **Corroboration-gated alerting** — an alert requires ≥2 independent sensor modalities agreeing, plus temporal persistence | False alarms are the #1 reason safety tech gets switched off. This is why we run both sensing lanes. |
| **D5** | **Privacy is the architecture, not a policy page** — raw location never leaves the device; CV emits numbers, never imagery | A crowd-safety system that surveils the crowd will never be deployed. Ours mathematically cannot identify anyone. |

### 1.5 Scoring strategy

The judging rubric is public. We optimise against it explicitly.

| Criterion | Weight | How CrowdShield wins it |
|---|---|---|
| **Innovation & Originality** | **40%** | D1–D5 above. The counterfactual twin (D3) is the demo's centrepiece — it is the thing judges will not have seen elsewhere. |
| **Technical Feasibility** | **30%** | Boring, provable stack. Classical, citable models (Daganzo CTM, Helbing pressure, Fruin LOS) rather than an untrained black-box net. Everything runs on a laptop CPU. Honest "won't build" list. |
| **User Friendliness** | **20%** | Control room designed for a stressed operator at 2 a.m.: one screen, one risk number, one recommended action. Voice input. Citizen app is 3 taps to safety. |
| **Data Ethics & Privacy** | **10%** | On-device zoning, differential privacy on published counts, k-anonymity suppression, rotating anonymous IDs, zero biometrics, DPDP Act 2023 mapping, immutable audit ledger, human-in-the-loop on every action. |

---

## 2. Scope decisions & honest constraints

### 2.1 Stated assumptions

| # | Assumption |
|---|---|
| A1 | Solo builder, ~11 productive hours/day × 5 days ≈ **55 hours total**. This is aggressive; the cut-lines exist because of it. |
| A2 | Judges evaluate a **live or recorded demo + code**, not a field deployment. Realism of the *architecture* is graded; production hardening is not. |
| A3 | "Reporting portal" in the deliverables list is satisfied by CrowdShield Command, which contains **both** a live command view **and** a Reports/analytics section with incident records and AI-generated after-action reports. We build both readings to remove ambiguity. |
| A4 | No real venue CCTV is available. The CV lane runs against **pre-recorded crowd video** treated as a live feed — architecturally identical, since the adapter consumes frames. |
| A5 | No real crowd of 40,000 phones is available. The phone-mesh is proven with **real devices (2–3) reporting through the real pipeline**, with a synthetic swarm supplying volume. The code path is identical for both. |
| A6 | Anthropic API access is available. Total AI spend for the build is expected to be **under $25**. |
| A7 | Venue is fictional but realistic: a temple-festival ground, the highest-risk Indian venue archetype. |

### 2.2 Scope risk — read this before Day 1

Running **both** sensing lanes solo is the single biggest schedule risk in this plan.
It is affordable **only** because of one architectural decision:

> **Every sensor — phone, camera, simulator — emits the exact same `Observation` event
> into the exact same `/v1/observations` endpoint, and the fusion layer never knows or
> cares which produced it.**

This turns "build two systems" into "build one system and two thin adapters"
(~200 lines each). If you find yourself writing sensor-specific logic *inside* the risk
engine, stop — that is the failure mode that makes this plan miss.

**Trigger to descope:** if the CV adapter is not emitting valid observations by
**18:00 on Day 2**, freeze it at whatever works, mark it "Lane B — partial", and proceed.
The phone-mesh lane plus the simulator is a complete, defensible demo on its own.

### 2.3 Explicitly out of scope

Naming these earns credibility; hiding them loses it. State them in the deck.

- Production CCTV integration at venue scale (RTSP fleet management, GPU cluster)
- A trained deep-learning forecast model (we use analytic + physical forecasting, and say so)
- Multi-tenant/multi-venue administration
- Production auth & RBAC (demo uses a single seeded operator login)
- Native app-store builds (Expo Go / EAS Update is the distribution for judging)
- Real SMS/IVR gateway integration (designed and stubbed; push notifications are live)
- Crowd *counting* accuracy benchmarking against ground truth — we calibrate, not benchmark

### 2.4 MoSCoW

| Priority | Items |
|---|---|
| **Must** (disqualification / core score) | Mobile app · Command portal · Risk detection + alerting · Digital twin · One live AI feature · Architecture diagram · Source code · Pitch deck · Demo video · Documentation |
| **Should** (the 40% innovation score) | Counterfactual intervention engine · CV lane · Multilingual broadcast · Marshal role & dispatch · DP/k-anon privacy layer |
| **Could** (bonus features) | Voice command centre · Offline degraded mode · Hash-chained audit ledger · AI after-action report · Particle flow visualisation |
| **Won't** | Everything in §2.3 |

---

## 3. System architecture

### 3.1 High-level dataflow

```
  ┌──────────── SENSING LANES (all emit one identical Observation schema) ────────────┐
  │                                                                                   │
  │  LANE A · Phone Mesh          LANE B · Vision Edge         LANE C · Synthetic     │
  │  ┌──────────────────┐         ┌──────────────────┐         ┌──────────────────┐   │
  │  │ Companion App    │         │ vision worker    │         │ CTM simulator    │   │
  │  │ • coarse GPS     │         │ • YOLO → count   │         │ • scenario yaml  │   │
  │  │ • ON-DEVICE      │         │ • Farnebäck → v  │         │ • 50k agents     │   │
  │  │   point-in-poly  │         │ • homography     │         │ • replay clock   │   │
  │  │ • accel → motion │         │ • frames NEVER   │         │                  │   │
  │  │ • raw GPS never  │         │   leave the edge │         │                  │   │
  │  │   transmitted    │         │                  │         │                  │   │
  │  └────────┬─────────┘         └────────┬─────────┘         └────────┬─────────┘   │
  └───────────┼────────────────────────────┼────────────────────────────┼─────────────┘
              │                            │                            │
              └────────────► POST /v1/observations  ◄───────────────────┘
                                      │
  ┌───────────────────────────────────▼───────────────────────────────────────────────┐
  │                          CROWDSHIELD CORE  (FastAPI, 2 s tick)                    │
  │                                                                                   │
  │   ┌───────────────┐   ┌──────────────┐   ┌───────────────┐   ┌────────────────┐   │
  │   │ PRIVACY GATE  │──►│    FUSION    │──►│  RISK ENGINE  │──►│ ALERT GATE     │   │
  │   │ • k-anon k=5  │   │ • per-zone   │   │ • ρ, v̄, σ²ᵥ   │   │ • persistence  │   │
  │   │ • Laplace DP  │   │   weighted   │   │ • P = ρ·σ²ᵥ   │   │ • corroboration│   │
  │   │ • rotate IDs  │   │ • confidence │   │ • ∇·v         │   │ • hysteresis   │   │
  │   │ • drop raw    │   │ • staleness  │   │ • CRS, TTC    │   │                │   │
  │   └───────────────┘   └──────┬───────┘   └───────┬───────┘   └───────┬────────┘   │
  │                              │                   │                   │            │
  │                       ┌──────▼───────────────────▼───────────────────▼────────┐   │
  │                       │        DIGITAL TWIN  (NetworkX zone graph)            │   │
  │                       │  • live state  • CTM forward-sim  • risk-weighted A*  │   │
  │                       └──────┬────────────────────────────────────────┬───────┘   │
  │                              │                                        │           │
  │              ┌───────────────▼──────────────┐        ┌────────────────▼────────┐  │
  │              │  INTERVENTION ENGINE          │        │  AI LAYER (Claude)      │  │
  │              │  • enumerate candidate actions│◄──────►│  • copilot (tool use)   │  │
  │              │  • counterfactual CTM ×N      │        │  • multilingual broadcast│ │
  │              │  • rank by Δpeak-P, ΔTTC      │        │  • incident summaries   │  │
  │              └───────────────┬───────────────┘        │  • after-action report  │  │
  │                              │                        └────────────┬────────────┘  │
  │                       ┌──────▼────────────────────────────────────▼────────────┐   │
  │                       │  AUDIT LEDGER (append-only, SHA-256 hash chain)        │   │
  │                       └───────────────────────┬───────────────────────────────┘   │
  └───────────────────────────────────────────────┼───────────────────────────────────┘
                                                  │
                    ┌─────────────────────────────┴─────────────────────────┐
                    │                                                       │
              WS /v1/stream                                          Expo Push
                    │                                                       │
        ┌───────────▼────────────┐                          ┌───────────────▼──────────┐
        │  CROWDSHIELD COMMAND    │                          │  CROWDSHIELD COMPANION   │
        │  (React + MapLibre)     │                          │  (Expo / React Native)   │
        │  • live map + heat      │                          │  Visitor: map, my zone,  │
        │  • risk & TTC panel     │                          │   safest route, alerts,  │
        │  • what-if simulator    │                          │   report, privacy centre │
        │  • alert & incident feed│                          │  Marshal: task inbox,    │
        │  • voice copilot        │                          │   zone brief, escalate   │
        │  • Reports / analytics  │                          │  Offline: cached twin    │
        └─────────────────────────┘                          └──────────────────────────┘
```

**The single most important line in this diagram** is that all three sensing lanes
converge on one endpoint with one schema. Draw it this way in the submitted
architecture diagram — it is the thing that makes the design read as *engineered*
rather than assembled.

### 3.2 Technology stack

| Layer | Choice | Justification |
|---|---|---|
| Core API | **Python 3.11 · FastAPI · Uvicorn · Pydantic v2** | The risk engine is numeric and the CV lane is Python-native. One language across both avoids a service boundary you'd have to maintain solo. |
| Numerics | **NumPy**, **NetworkX** | CTM and pressure maths are ~200 lines of NumPy. NetworkX gives the twin graph + A* routing free. |
| Realtime | **FastAPI WebSocket** hub, 2 s broadcast tick | One connection carries zone state, alerts, incidents, and actions. No message broker needed at this scale. |
| Storage | **SQLite** via SQLModel + in-process ring buffer for hot state | 5-day solo build. Zero ops. Swap to Postgres/TimescaleDB is a connection-string change — document that, don't do it. |
| Vision | **OpenCV** + **Ultralytics YOLO11n** | YOLO for count; Farnebäck dense optical flow for the velocity field. Both CPU-real-time at 640 px. |
| Dashboard | **Vite + React 18 + TypeScript + Tailwind + MapLibre GL JS** | Vite starts faster than Next for a client-only app. MapLibre needs no API token. Recharts for trends. |
| Mobile | **Expo SDK 51+ · expo-router · react-native-maps** | One codebase, QR-code distribution for judges, push notifications built in. `expo-location`, `expo-sensors`, `expo-notifications`, `expo-sqlite`. |
| AI | **Anthropic Python SDK — `claude-opus-5`** | Copilot with real tool use, structured multilingual output, incident summarisation. |
| Voice | **Web Speech API** (`SpeechRecognition` + `speechSynthesis`) | Browser-native, zero infra, zero cost, zero latency. Covers the "voice-enabled command centre" bonus outright. |
| Deploy | Local + ngrok for the demo; Railway (API) + Vercel (dashboard) as the deployed fallback | Record the video against local for reliability; have the deployed URL ready in case judges click. |

### 3.3 Repository layout

```
crowdshield/
├── apps/
│   ├── api/                    # FastAPI — Core
│   │   ├── main.py             # app, routers, WS hub, tick loop
│   │   ├── schemas.py          # Pydantic contracts (source of truth)
│   │   ├── privacy.py          # k-anonymity gate, Laplace DP, ID rotation
│   │   ├── fusion.py           # multi-modal per-zone fusion + confidence
│   │   ├── risk.py             # ρ, v̄, σ²ᵥ, ∇·v, P, CRS, TTC
│   │   ├── alerting.py         # persistence + corroboration + hysteresis
│   │   ├── twin.py             # venue graph, CTM step, risk-weighted A*
│   │   ├── interventions.py    # candidate enumeration + counterfactual ranking
│   │   ├── ai/
│   │   │   ├── copilot.py      # tool_runner agent
│   │   │   ├── tools.py        # query_state / run_counterfactual / draft_broadcast / dispatch
│   │   │   ├── broadcast.py    # multilingual structured output
│   │   │   └── reports.py      # incident summaries + after-action report
│   │   ├── ledger.py           # SHA-256 hash-chained audit log
│   │   └── store.py            # SQLModel models + ring buffer
│   ├── vision/                 # Lane B — edge CV worker (separate process)
│   │   ├── worker.py           # frame loop → observations
│   │   ├── detect.py           # YOLO11n person count
│   │   ├── flow.py             # Farnebäck velocity field → v̄, σ²ᵥ, ∇·v
│   │   └── homography.py       # image plane → floor plane
│   ├── sim/                    # Lane C — synthetic crowd
│   │   ├── engine.py           # CTM agent-flow simulator
│   │   └── scenarios/          # *.yaml scripted scenarios
│   ├── dashboard/              # CrowdShield Command (Vite React)
│   └── mobile/                 # CrowdShield Companion (Expo)
├── data/
│   ├── venue/mela-ground.twin.json
│   ├── calib/cam-east-corridor.homography.json
│   └── media/east-corridor-sample.mp4
├── docs/
│   ├── PRD.md                  # this file
│   ├── ARCHITECTURE.md
│   ├── TECH_CHOICES.md
│   ├── PRIVACY_AND_COMPLIANCE.md
│   ├── API.md
│   └── DEMO_SCRIPT.md
└── README.md
```

---

## 4. The digital twin

### 4.1 Venue model

The demo venue is **Mela Ground** — a fictional temple-festival site modelled on the
archetype where Indian stampedes actually occur: a wide approach that funnels into a
narrow corridor toward a high-value destination, with bidirectional flow.

| Element | Count | Notes |
|---|---|---|
| Zones | 14 | Polygons with area (m²), nominal capacity, type |
| Gates | 6 | G1–G6, controllable open/closed, throughput cap |
| Exits | 4 | E1–E4, emergency-openable |
| Edges | ~22 | Passages with width (m), direction, flow capacity |

**The designed failure point:** `Z05 East Corridor` — a 6 m-wide passage carrying
inbound darshan queue *and* outbound prasad-counter return traffic. Counterflow in a
narrow edge is the canonical crush geometry (Hathras 2024, and most temple incidents).
The scripted scenario drives a surge into it.

### 4.2 Twin schema

```jsonc
{
  "venue_id": "mela-ground",
  "name": "Mela Ground, Shakti Temple Complex",
  "crs": "EPSG:4326",
  "zones": [
    {
      "id": "Z05",
      "name": "East Corridor",
      "type": "corridor",              // corridor | plaza | queue | gate | exit | facility
      "area_m2": 720,
      "nominal_capacity": 2880,        // area × 4 p/m² (Orange threshold)
      "polygon": [[85.8412,20.2961], ...],
      "sensors": ["cam-east-corridor", "mesh"]
    }
  ],
  "edges": [
    {
      "id": "Z04->Z05",
      "from": "Z04", "to": "Z05",
      "width_m": 6.0,
      "length_m": 120,
      "bidirectional": true,
      "specific_flow": 1.3,            // persons / m / s  (max ≈ width × 1.3 = 7.8 p/s)
      "state": "open"                  // open | one_way_fwd | one_way_rev | closed
    }
  ],
  "gates": [
    { "id": "G3", "zone": "Z04", "state": "open", "max_throughput_pps": 8.0, "role": "entry" }
  ]
}
```

`nominal_capacity`, `specific_flow`, and the density thresholds are the **calibration
surface**. Expose them in a config file, not in code — an operator tuning their venue is
a feature, and judges notice when a system is configurable.

### 4.3 Crowd simulation — Cell Transmission Model

We do **not** run per-agent social-force physics for 50,000 people. We run a
**Cell Transmission Model** (Daganzo, 1994) adapted to pedestrian flow: each zone is a
cell, and flow across an edge each step is

```
flow(i→j) = min( demand_i,  supply_j,  edge_capacity_ij )

  demand_i       = occupancy_i × egress_propensity_i(destination)
  supply_j       = max(0, jam_capacity_j − occupancy_j)
  edge_capacity  = width_m × specific_flow × dt × direction_factor
```

**Why this is the right call:**

- **Fast.** 14 zones × 900 steps runs in ~10 ms. That is what makes running *N*
  counterfactuals interactively possible — which is the entire D3 differentiator.
- **Citable.** CTM is a 30-year-old, peer-reviewed traffic-flow model. Judges assessing
  technical feasibility can verify it exists. An LSTM you trained on synthetic data in a
  hackathon cannot be verified and invites scepticism.
- **Explainable.** Every predicted number traces to a capacity constraint you can point at.

**Visual honesty:** the dashboard renders drifting particles whose density and direction
are *derived from* zone-level CTM flows. It looks like agent simulation because it is a
faithful rendering of the flow field — but state your simplification in the docs. Do not
claim per-agent simulation.

### 4.4 Risk-weighted safe routing

Safest-route is A* over the twin graph where edge cost is not distance but **exposure**:

```
cost(edge) = length_m / walking_speed
           × (1 + α · CRS_downstream/100)      # avoid dangerous zones
           × (1 + β · counterflow_ratio)        # avoid swimming upstream
           + γ · queue_delay_estimate           # avoid gate backlogs

  α = 3.0, β = 1.5, γ = 1.0   (tunable in config)
```

This is why "safest route" ≠ "shortest route", which is exactly the point to make on
camera: the app routes a visitor *away* from the 200 m exit and toward the 400 m exit,
and the operator can see why.

---

## 5. Sensing & fusion

### 5.1 The universal Observation contract

Everything in §5 exists to produce this one object. Freeze it on Day 1 morning; changing
it later cascades through five modules.

```python
class Observation(BaseModel):
    obs_id:      str
    zone_id:     str
    source_id:   str                 # "mesh", "cam-east-corridor", "sim"
    modality:    Literal["mesh", "vision", "sim", "manual"]
    ts:          datetime

    # Any subset may be present; fusion handles missing fields.
    count:       int   | None = None   # persons observed in zone
    density:     float | None = None   # persons / m²
    velocity:    tuple[float, float] | None = None   # mean (vx, vy) m/s, venue frame
    speed_var:   float | None = None   # σ²ᵥ  (m/s)²
    divergence:  float | None = None   # ∇·v  s⁻¹  (negative = compressing)
    motion_mix:  dict[str, float] | None = None   # {"still":.4,"walking":.5,"jostling":.1}

    coverage:    float = 1.0           # 0–1 fraction of zone this source can see
    confidence:  float = 1.0           # 0–1 source self-assessed quality
```

**Rule: no field in this object can identify a person.** No IDs, no tracks, no images,
no coordinates finer than a zone. This is enforced by the schema, not by policy.

### 5.2 Lane A — Phone Mesh

Every attendee's phone becomes an anonymous density sensor. This is D1, and it is what
makes CrowdShield deployable at a village mela with zero infrastructure budget.

**On-device pipeline (nothing below the line ever leaves the phone):**

```
expo-location (accuracy: Balanced, ~100 m)  ──┐
expo-sensors accelerometer @ 20 Hz         ──┤
                                             ▼
              point-in-polygon against the cached twin  →  zone_id
              accel variance windowing               →  motion_state
              consecutive-zone displacement / Δt     →  speed_bucket
─────────────────────────── PRIVACY BOUNDARY ─────────────────────────────
              transmit ONLY: { zone_id, motion_state, speed_bucket,
                               ephemeral_id, ts }         every 12 s
```

**Motion classification** is deliberately not ML — it is three thresholds on the
rolling variance of accelerometer magnitude:

| Class | Signal | Meaning |
|---|---|---|
| `still` | var < 0.05 | Stationary — queueing or stuck |
| `walking` | 0.05 ≤ var < 0.8 | Normal gait |
| `jostling` | var ≥ 0.8 with low net displacement | **High-energy movement without progress — the mechanical signature of a compressing crowd** |

`jostling` is the highest-value signal in the whole system and it costs nothing. A crowd
where 30% of phones report high acceleration variance and near-zero displacement is a
crowd being pushed. No camera can see that as directly.

**Cold-start reality:** phone-mesh needs adoption to reach useful coverage. The system
handles this explicitly — `coverage` on each observation reflects estimated mesh
penetration, and fusion downweights low-coverage zones rather than trusting them. Say
this out loud in the pitch; judges will ask, and having an answer is worth more than
pretending the problem doesn't exist. The mitigation is also stated: mesh penetration is
bootstrapped by making the app worth installing on its own (live queue times, safest
route, lost-person reporting).

### 5.3 Lane B — Vision Edge

Runs at the edge (on-prem box or the camera's host), consuming any RTSP/file source.

| Stage | Method | Output |
|---|---|---|
| Count | Ultralytics **YOLO11n**, `classes=[0]`, conf 0.25, imgsz 640 | person count in each zone polygon |
| Velocity field | **Farnebäck dense optical flow** (`cv2.calcOpticalFlowFarneback`) | per-pixel flow → floor-plane `v̄`, `σ²ᵥ`, `∇·v` |
| Geometry | 4-point **homography** (`cv2.findHomography`), calibrated once per camera | image px → venue metres, so speeds are real m/s |

**Why optical flow and not tracking.** Multi-object tracking in dense crowds is fragile,
slow, and — critically — *re-identifies individuals*, which we have promised not to do.
Dense optical flow yields exactly the three quantities the risk model needs
(`v̄`, `σ²ᵥ`, `∇·v`) with no identity, no training, and real-time CPU performance. It is
the better engineering choice *and* the better ethics choice, which is a point worth
making explicitly in the deck.

**Detection saturation.** YOLO undercounts above roughly 4–5 p/m² as occlusion dominates.
We handle this honestly: above a per-camera calibrated saturation point, the adapter
lowers its self-reported `confidence` on `count` while keeping `confidence` on the flow
fields high — optical flow does not saturate. Fusion then leans on mesh for density and
on vision for dynamics. Document this; it is a mature answer to a question judges may ask.

**Privacy at the edge:** frames are processed in memory and discarded. Nothing is
persisted, transmitted, or logged except the numeric `Observation`. No face detection
model is loaded anywhere in the codebase.

### 5.4 Lane C — Synthetic swarm

The simulator is not a mock — it is a first-class subsystem and a **bonus deliverable**
("AI-powered simulation of crowd movement"). It drives the demo, supplies the volume that
real testing cannot, and is the same CTM engine the counterfactual estimator uses.

Scenario file (`apps/sim/scenarios/darshan-surge.yaml`):

```yaml
name: Evening darshan surge with corridor counterflow
duration_min: 45
population: 42000
arrival_profile:
  - { t_min: 0,  gate: G1, rate_pps: 6 }
  - { t_min: 8,  gate: G3, rate_pps: 14 }    # bus convoy arrives
  - { t_min: 18, gate: G3, rate_pps: 22 }    # surge begins
events:
  - { t_min: 21, type: edge_state, edge: "Z05->Z06", state: closed,
      reason: "Barricade collapse reported" }              # <-- the trigger
  - { t_min: 24, type: counterflow, edge: "Z04->Z05", ratio: 0.35 }
expected_outcome: "Z05 reaches CRS>80 at ~t=29min without intervention"
```

Scenarios must include at least one **benign** run (`busy-but-safe.yaml`, 2 hours) used
to measure the false-positive rate — see §6.5.

### 5.5 Privacy gate (pre-fusion)

Every observation passes through `privacy.py` **before** anything else touches it.

| Control | Implementation | Parameter |
|---|---|---|
| **Ephemeral IDs** | Client-generated random ID, rotated on a fixed schedule; used only for per-tick dedupe, never stored | rotate every **15 min** |
| **k-anonymity suppression** | A zone with fewer than *k* distinct mesh reporters publishes no mesh-derived figure | **k = 5** |
| **Differential privacy** | Laplace noise added to published zone counts: `n' = n + Lap(Δf/ε)`, Δf = 1 | **ε = 1.0** per zone per epoch |
| **Coordinate stripping** | Schema has no lat/lng field. Server rejects any payload containing one. | enforced |
| **Retention** | Raw observations 24 h; anonymised zone time-series 30 d; audit ledger 1 y | configurable |

**On DP noise magnitude:** with ε = 1.0 and sensitivity 1, noise standard deviation is
≈1.41 persons — irrelevant against zone occupancies in the hundreds or thousands, while
providing a formal guarantee that no individual's presence is inferable. Put this
calculation in the compliance doc; it demonstrates the privacy layer is real engineering
rather than a claim.

### 5.6 Fusion

Per zone, per tick, combine all fresh observations into one authoritative `ZoneState`:

```
w(obs) = confidence × coverage × staleness_decay(age)
         where staleness_decay = exp(−age_seconds / 30)

density_fused    = Σ w·density / Σ w
velocity_fused   = Σ w·velocity / Σ w                    (vector mean)
speed_var_fused  = Σ w·speed_var / Σ w
divergence_fused = Σ w·divergence / Σ w

zone_confidence  = 1 − Π(1 − confidence_i)               # independent-source combination
modalities_agree = |ρ_mesh − ρ_vision| / max(ρ) < 0.35   # feeds the corroboration gate
```

`zone_confidence` is surfaced on the dashboard per zone. An operator seeing "Z05: RED,
confidence 92%, mesh+vision agree" trusts the system in a way that a bare red square
never earns. **Displayed uncertainty is a user-friendliness feature, not a weakness.**

---

## 6. Risk engine — the technical core

This section is the intellectual heart of the submission. It is where "we detect crowds"
becomes "we predict crush". Build it carefully and explain it well.

### 6.1 Per-zone state vector

Recomputed every **2 s** tick for all 14 zones:

| Symbol | Name | Unit | Source |
|---|---|---|---|
| `ρ` | Density | persons/m² | fused count ÷ zone area |
| `ρ̇` | Density rate of change | p/m²/min | 60 s linear regression on ρ |
| `v̄` | Mean velocity | m/s | fused vector |
| `σ²ᵥ` | Velocity variance | (m/s)² | fused; the turbulence proxy |
| `∇·v` | Flow divergence | s⁻¹ | fused; **negative = compression** |
| `κ` | Counterflow ratio | 0–1 | fraction of flow opposing the dominant direction |
| `J` | Jostle fraction | 0–1 | mesh `motion_mix["jostling"]` |
| `Q` | Throughflow | persons/s | flow across the zone's controlling edge |

### 6.2 Crowd Pressure Index

Following Helbing, Johansson & Al-Abideen (2007), *Dynamics of crowd disasters: An
empirical study* — the study of the 2006 Jamarat disaster that established crowd
turbulence as the mechanism of crowd death:

```
P = ρ · σ²ᵥ                    [ persons·m⁻²·(m/s)²  ≡  s⁻² ]
```

Their empirical finding: crowd turbulence sets in around **P ≈ 0.02 s⁻²**, and fatal
crowd disasters occurred in the **0.02–0.05 s⁻²** band. We adopt `P_crit = 0.02` as the
turbulence-onset threshold, exposed as a calibration constant.

**This is the differentiator in one line: density tells you a crowd is big; pressure
tells you it is dangerous.** A packed but *still* crowd (high ρ, low σ²ᵥ) at a concert is
safe. A moderately dense crowd being pushed from behind (moderate ρ, high σ²ᵥ, negative
∇·v) is minutes from a crush. Threshold-on-density systems cannot tell these apart.
CrowdShield can.

### 6.3 Crush Risk Score (CRS)

A transparent weighted logistic over five normalised, physically-meaningful factors:

```
z =  w₁·norm(ρ / ρ_crit)          # sheer density              w₁ = 1.6
   + w₂·norm(P / P_crit)          # crowd turbulence           w₂ = 2.2   ← dominant
   + w₃·norm(max(0, −∇·v) / D₀)   # active compression         w₃ = 1.8
   + w₄·κ                          # counterflow conflict       w₄ = 1.2
   + w₅·norm(ρ̇ / R₀)              # rate of deterioration      w₅ = 1.0
   + w₆·J                          # jostle fraction (mesh)     w₆ = 0.8
   − b                             # bias                       b  = 4.0

CRS = 100 / (1 + e^(−z))
```

Every alert ships with its **factor decomposition** — the per-term contribution, rendered
as a stacked bar in the UI. The operator never sees an unexplained number. This is
simultaneously the innovation story (explainable risk), the user-friendliness story
(operator trust), and the ethics story (auditable automated decisions).

**Weights are hand-set, not learned — and we say so.** With no labelled stampede dataset,
a learned model would be fitted to our own simulator, which is circular. Hand-set weights
grounded in published crowd-safety literature are the honest and more defensible choice
for a 5-day build. State this in `TECH_CHOICES.md`; judges reward the candour and it
pre-empts the obvious critique.

### 6.4 Risk levels (Fruin LOS + crowd-safety practice)

| Level | Density | Typical CRS | Meaning | Default posture |
|---|---|---|---|---|
| 🟢 **Green** | ≤ 2 p/m² | 0–29 | Free movement | Monitor |
| 🟡 **Amber** | 2–4 p/m² | 30–54 | Dense, movement restricted | Watch, pre-stage marshals |
| 🟠 **Orange** | 4–5 p/m² | 55–74 | Movement involuntary, risk onset | **Intervene now** |
| 🔴 **Red** | ≥ 5 p/m² | 75–89 | Crush conditions | Emergency protocol |
| ⚫ **Critical** | ≥ 6 p/m² | 90–100 | Progressive crowd collapse likely | All exits, full evacuation |

Grounded in Fruin's Level of Service framework and standard crowd-safety guidance that
4–5 p/m² is where involuntary contact begins and ≥6 p/m² is where crowd collapse
occurs. **These are calibration defaults, not physical constants** — flag that clearly.

### 6.5 Forecasting: Time-To-Critical (TTC)

This delivers the Success Vision's "alert 10 minutes before". Two estimators run in
parallel and we take the **more pessimistic**:

**Estimator 1 — Trend extrapolation.** Holt's linear exponential smoothing on ρ and P over
a 5-minute window, projected forward to the threshold crossing. Fast, always available,
weak at turning points.

**Estimator 2 — Twin propagation (the good one).** Run the CTM forward 15 minutes from
current state with current gate/edge configuration and current inflow rates. Report the
first minute at which any zone crosses Orange. This is *causal*: it knows a surge at G3
will arrive at Z05 in ~4 minutes because it knows the graph, the distances, and the
capacities.

```
TTC = min( TTC_trend, TTC_twin )
Alert fires when TTC ≤ 10 min and CRS ≥ 55 and the corroboration gate passes.
```

Estimator 2 is what makes the promise credible. Trend extrapolation alone gives you
maybe 2 minutes of warning; propagating a known inflow through a known graph gives you
the full transit time of the venue.

### 6.6 Alert gate — false-alarm suppression

An explicitly listed constraint, and the reason both sensing lanes exist. Three
independent gates, all of which must pass:

| Gate | Rule | Rationale |
|---|---|---|
| **Persistence** | Condition holds for ≥ 3 consecutive ticks (6 s) | Kills single-frame CV glitches and GPS jitter |
| **Corroboration** | ≥ 2 independent modalities present **and** agreeing (`modalities_agree`), **or** a single modality with `zone_confidence ≥ 0.85` | A camera artefact and a GPS drift do not correlate. Real crowds do. **This is the payoff for running both lanes.** |
| **Hysteresis** | Escalate at threshold `T`; de-escalate only below `T − 8` CRS points, and only after 60 s | Prevents the alert flapping that makes operators disable systems |

**Measure this.** Run `busy-but-safe.yaml` (2 hours of high-but-benign density) and report
the false-positive count. A stated number — "0 false alarms across a 2-hour benign replay"
— is far more persuasive than the word "robust". Put it on a slide.

---

## 7. Intervention engine — predictive → prescriptive

This is **D3**, the highest-value differentiator, and the centrepiece of the demo video.

### 7.1 Candidate action space

When a zone escalates to Orange or above, the engine enumerates every legal action from
the twin's current configuration:

| Action | Twin effect | Real-world instruction |
|---|---|---|
| `OPEN_GATE(g)` | gate state → open | Open Gate 4 for outbound relief |
| `CLOSE_GATE(g)` | gate state → closed, inflow → 0 | Hold entry at Gate 3 |
| `METER_GATE(g, rate)` | throughput cap → rate | Meter Gate 3 to 6 persons/s |
| `ONE_WAY(edge, dir)` | edge → one-way, κ → 0 | Make East Corridor inbound-only |
| `OPEN_EMERGENCY_EXIT(e)` | new high-capacity sink | Open Emergency Exit E3 |
| `DIVERT(from, to)` | shift egress propensity | Route new arrivals via West Lawn |
| `DEPLOY_MARSHALS(zone, n)` | +12% edge throughput, −20% κ | Send 8 marshals to Z05 |
| `BROADCAST(zone, msg)` | −10% arrival rate to zone | Multilingual announcement |

Effect coefficients are configured constants derived from crowd-management practice, and
are **labelled as estimates in the UI**. Do not present them as measured truth.

### 7.2 Counterfactual ranking

```
baseline = CTM_forward(twin_state, horizon=15min, actions=[])

for action in legal_actions:
    outcome = CTM_forward(twin_state, horizon=15min, actions=[action])
    score(action) = 0.45 · Δpeak_pressure_reduction
                  + 0.30 · Δtime_to_critical_gained
                  + 0.15 · Δpeople_exposed_to_Orange_plus
                  − 0.10 · operational_cost(action)

# also evaluate the top-3 pairwise combinations
return top_3 ranked, each with predicted deltas + the projected risk curve
```

At 14 zones the CTM step is ~10 ms, so a full 15-minute horizon is ~90 steps ≈ 1 s per
candidate. With ~20 candidates plus combinations, the whole sweep completes in about
**2–3 seconds** — fast enough to feel interactive. If it is not, cut the horizon to
10 minutes and the step to 2 s before you cut candidates.

### 7.3 What the operator sees

```
⚠  Z05 EAST CORRIDOR — CRUSH RISK 84  ·  CRITICAL IN 8 MIN  ·  confidence 92%
   Drivers:  turbulence 38%  ·  compression 27%  ·  counterflow 19%  ·  density 16%
   Corroborated by: cam-east-corridor + phone-mesh (n=1,247)

   RECOMMENDED INTERVENTIONS                        peak P     lead time   exposed
   ① One-way inbound Z04→Z05  +  Open Exit E3        −41%       +11 min     −3,400
   ② Meter Gate 3 to 6 p/s                           −28%        +6 min     −1,900
   ③ Deploy 8 marshals to Z05                        −12%        +3 min       −620

   [ ▶ Preview ① on twin ]   [ ✓ Approve & Execute ]   [ ✎ Modify ]   [ ✕ Dismiss ]
```

**Every action is human-approved.** The system recommends and predicts; the authority
decides. There is no autonomous execution path in the codebase — that is a deliberate
design position, and it belongs in both the ethics section and the pitch.

### 7.4 Execution fan-out

On approval, one atomic action produces:

1. Twin configuration updated → risk re-forecast immediately
2. Marshal tasks dispatched to the assigned marshals' phones (push + task inbox)
3. Multilingual broadcast pushed to affected-zone visitors with a personalised safe route
4. Audit ledger entry written: who approved, what, why, predicted vs. actual outcome
5. Dashboard timeline entry with the counterfactual attached

Then — and this is the closing beat of the demo — the **actual** risk curve is overlaid
on the **predicted** curve, so the operator can see whether the model was right. Prediction
accuracy accumulates into the after-action report.

---

## 8. AI layer

Four capabilities, one integration. Together they cover **four of the five bonus
features** (voice-enabled command centre, multilingual AI assistant, generative AI
incident summaries, and — with the twin — AI simulation).

**Model:** `claude-opus-5` throughout, with adaptive thinking. Cost is controlled with
the `effort` parameter rather than by switching models — a translation call at
`effort: "low"` is cheap, while the copilot reasons at `high` where it matters.

```python
resp = client.messages.create(
    model="claude-opus-5",
    max_tokens=16000,
    thinking={"type": "adaptive"},
    output_config={"effort": "low"},          # "high" for the copilot
    betas=["server-side-fallback-2026-07-01"],
    fallbacks="default",                      # graceful degradation on refusal
    system=[{"type": "text", "text": VENUE_BRIEF,
             "cache_control": {"type": "ephemeral"}}],   # twin brief is stable → cache it
    messages=[...],
)
```

Cache the venue brief and twin description — they are stable across every call, which
keeps the copilot's per-turn cost near zero.

### 8.1 Command Copilot (tool use)

Not a chatbot bolted onto a dashboard. The copilot has **real tools** and operates the
system on the operator's behalf, with approval gates:

| Tool | Purpose |
|---|---|
| `get_zone_state(zone_id)` | Current metrics, level, confidence, factor decomposition |
| `get_venue_summary()` | All zones, ranked by risk, with trends |
| `run_counterfactual(actions[])` | Simulate an arbitrary action set on the twin |
| `draft_broadcast(zone, intent, languages[])` | Compose a multilingual announcement (returns draft; does not send) |
| `dispatch_marshals(zone, count)` | Stage a marshal task (returns proposal; requires approval) |
| `query_history(zone, window)` | Time-series lookup for "what happened at 18:40?" |

Implemented with `client.beta.messages.tool_runner`, which drives the loop and gives
per-turn hooks — use those hooks for the approval gate: any tool that would change venue
state returns a **proposal object**, never an effect. The API's stateless tools cannot
open a gate; only an operator clicking Approve can.

**Voice.** Browser-native Web Speech API for both directions: `SpeechRecognition` for
"What's happening at Gate 3 and what are my options?", `speechSynthesis` for the spoken
reply. Zero infrastructure, zero cost, works offline-ish, and it demos beautifully. Add a
push-to-talk button — always-on mics in a noisy control room are a usability trap.

### 8.2 Multilingual broadcast generation

Announcements must be calm, specific, actionable, and correct in eight languages. Use
**structured outputs** so the response is a validated object, not prose you have to parse:

```python
class Broadcast(BaseModel):
    severity: Literal["info", "advisory", "urgent"]
    languages: dict[str, str]     # {"hi": "...", "or": "...", "en": "...", ...}
    sms_short: dict[str, str]     # ≤160 chars per language, for the SMS/IVR fallback
    pa_script: dict[str, str]     # phrasing tuned for a public-address system

resp = client.messages.parse(
    model="claude-opus-5",
    output_config={"format": Broadcast, "effort": "low"},
    ...
)
```

**Languages:** English, Hindi, Odia, Bengali, Tamil, Telugu, Marathi, Kannada.

**Panic-avoidance is a prompt requirement, not an afterthought.** The system prompt
constrains output to: no alarming words ("stampede", "crush", "danger", "emergency"
unless severity is `urgent`), always give a specific action and a specific direction,
name a landmark rather than a zone code, keep sentences under 12 words. Show a
side-by-side of a naive announcement vs. a CrowdShield announcement in the deck — it
lands hard because "what announcements should be made to reduce panic?" is a question the
problem statement asks verbatim.

Every generated broadcast is **operator-approved before send**, and both the draft and
the approval are written to the ledger.

### 8.3 Incident summarisation

Citizen incident reports arrive as free text in eight languages, from panicking people.
Claude normalises each into a structured incident: category, severity, zone, extracted
entities, deduplication key. Twelve reports of "barricade broke near the prasad counter"
collapse into **one** incident with corroboration count 12 — which is itself a strong
signal and gets weighted into CRS as a manual-modality observation.

### 8.4 After-action report

At scenario end (or on demand), generate a complete incident report for the Reports
portal: timeline, sensor evidence, risk trajectory, interventions taken with predicted vs.
actual outcome, model accuracy, and recommendations for future events. This is a
genuinely useful artefact for a district administration and it makes the "reporting
portal" deliverable unambiguous. Use streaming — the report is long.

---

## 9. CrowdShield Command (web portal)

### 9.1 Layout

```
┌────────────────────────────────────────────────────────────────────────────┐
│ CROWDSHIELD  ▸ Mela Ground   ● LIVE 18:42:07   👥 42,180   ⚠ 1 ORANGE      │
├──────────────────────────────────────┬─────────────────────────────────────┤
│                                      │  RISK BOARD                         │
│      LIVE VENUE MAP                  │  ┌───────────────────────────────┐  │
│      • zone polygons, risk-coloured  │  │ 🟠 Z05 East Corridor   CRS 84 │  │
│      • density heat overlay          │  │    critical in 8 min · 92%    │  │
│      • flow arrows (v̄ per zone)      │  │ 🟡 Z04 Approach        CRS 51 │  │
│      • particle flow animation       │  │ 🟢 Z06 Courtyard       CRS 22 │  │
│      • marshal pins                  │  └───────────────────────────────┘  │
│      • incident markers              │  RECOMMENDATIONS                    │
│                                      │  ① One-way Z04→Z05 + Exit E3        │
│      [Heat] [Flow] [Risk] [Camera]   │     −41% peak · +11 min · −3.4k     │
│                                      │     [Preview] [Approve] [Dismiss]   │
├──────────────────────────────────────┤                                     │
│  ZONE DRILL-DOWN · Z05               │  🎙 COPILOT                         │
│  ρ 4.8 p/m²  P 0.023 s⁻²  ∇·v −0.31  │  ┌───────────────────────────────┐  │
│  ┌────────────────────────────────┐  │  │ "Z05 is compressing. Inbound  │  │
│  │  pressure ▁▂▃▅▆█  + forecast   │  │  │  from G3 is 22 p/s against a  │  │
│  │  ─── actual   ┈┈┈ predicted    │  │  │  7.8 p/s corridor cap..."     │  │
│  └────────────────────────────────┘  │  └───────────────────────────────┘  │
│  Drivers: turbulence 38% ████        │  [ 🎤 hold to speak ]               │
│  Sources: cam-east ✓  mesh n=1,247 ✓ │                                     │
├──────────────────────────────────────┴─────────────────────────────────────┤
│ LIVE FEED  18:41 Mesh: jostle fraction Z05 → 0.31  ·  18:40 Citizen report │
│ ×12 "barricade broken" Z05  ·  18:39 Vision: divergence Z05 −0.31          │
└────────────────────────────────────────────────────────────────────────────┘
```

### 9.2 Views

| View | Contents |
|---|---|
| **Command** (default) | The layout above — the only screen an operator needs during an event |
| **Twin / What-if** | Free-form scenario sandbox: drag gate states, run the sim, compare outcomes. Pre-event planning tool. |
| **Analytics** | Zone trends, gate throughput, arrival profiles, dwell times, capacity utilisation over the event |
| **Incidents** | Citizen and marshal reports, AI-clustered, with status workflow |
| **Reports** | AI-generated after-action reports, exportable |
| **Audit** | Hash-chained ledger: every alert, recommendation, approval, and broadcast |
| **Privacy** | Live view of what is being collected, k-anon suppressions in effect, DP budget consumed |

The **Privacy view is a product feature, not a settings page.** An operator (and a judge)
can watch, in real time, that no personal data exists in the system. Nobody else will
build this.

### 9.3 Design principles

1. **One number, one action.** A stressed operator at 2 a.m. reads one risk score and one
   recommended action. Everything else is progressive disclosure.
2. **Colour is never the only channel.** Every risk level carries an icon and a label —
   colour-blind accessibility, and it survives a compressed demo video.
3. **Confidence is always visible.** Never show a number without its reliability.
4. **Dark theme by default.** Control rooms are dark; it also reads better on video.
5. **No modal blocks a live map.** Alerts slide in; they never cover the venue.

---

## 10. CrowdShield Companion (mobile)

Expo / React Native. **Two roles, one binary** — role is chosen at first launch and
switchable in settings. This satisfies "redistribute security personnel" with real
device-level task dispatch rather than a dashboard-only gesture.

### 10.1 Visitor experience

| Screen | Function |
|---|---|
| **Home** | Your zone + its live status in your language; "Comfortable · 4 min wait at Gate 3" |
| **Map** | Venue map, zones risk-coloured, your position, crowd-aware |
| **Safe Route** | Pick a destination or "Nearest safe exit" → risk-weighted route, turn-by-turn, with *why* ("avoiding East Corridor — congested") |
| **Alerts** | Multilingual push history; location-scoped so people are not alarmed about zones they are nowhere near |
| **Report** | One tap → category (crowd surge · medical · barricade · lost person · other) → optional photo/voice note → auto zone-tagged, no manual location entry |
| **Privacy** | Plain-language statement of exactly what is collected; a single toggle to stop contributing sensing while keeping alerts |

### 10.2 Marshal experience

| Screen | Function |
|---|---|
| **Tasks** | Dispatched assignments with zone, urgency, and reason. Accept → En route → On site → Complete |
| **Zone Brief** | Assigned zone's live metrics *and upstream pressure* — "3,000 people will reach you in 6 minutes" |
| **Escalate** | Verified on-ground report, weighted higher than citizen reports in fusion |
| **Roster** | Where other marshals are, so coverage gaps are visible |

### 10.3 Degraded mode (offline)

An explicitly listed constraint — network outages — and cheap to build for a large
narrative payoff.

- Twin geometry, zone polygons, and exit routes are cached in `expo-sqlite` on first launch
- With no connectivity: map, position, zone identification, and a **static safest-exit
  route** all still work, with a clear "last updated 4 min ago" banner
- Incident reports queue locally and flush on reconnect
- On-device sensing continues and batches observations for later upload

The framing for the pitch: *the moment a network fails is the moment a crowd is most
dangerous.* A safety app that dies with the network is not a safety app.

### 10.4 Consent flow

First launch shows a plain-language, non-dark-pattern consent screen:

> **CrowdShield keeps you safe without knowing who you are.**
> We record which *area* of the venue you are in — never your exact location, never your
> identity. Your phone works out its own area and sends only that. You can turn this off
> at any time and still receive safety alerts.
> [ Contribute anonymous safety data ]  [ Alerts only ]

Both buttons are equally weighted. "Alerts only" is a fully functional mode. This is a
DPDP Act consent notice done properly, and it is worth a slide.

---

## 11. API surface

Freeze this on Day 1. `docs/API.md` is generated from FastAPI's OpenAPI output — free,
and it counts toward the documentation deliverable.

### 11.1 Ingest & state

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/observations` | Batch sensor ingest — **the one door all lanes use** |
| `GET` | `/v1/twin` | Venue graph: zones, edges, gates (cached by the mobile app) |
| `GET` | `/v1/state` | Current `ZoneState[]` for all zones |
| `GET` | `/v1/zones/{id}` | Zone detail incl. factor decomposition and source list |
| `GET` | `/v1/zones/{id}/history?window=30m` | Time-series for charts |
| `WS` | `/v1/stream` | Live event stream (see §11.4) |

### 11.2 Risk, intervention & routing

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/v1/alerts?active=true` | Active alerts with TTC and drivers |
| `POST` | `/v1/interventions/simulate` | Counterfactual for an arbitrary action set |
| `GET` | `/v1/interventions/recommend?zone=Z05` | Ranked recommendations |
| `POST` | `/v1/interventions/apply` | Execute an approved action (auth + ledger) |
| `GET` | `/v1/routes/safe?from={zone}&to={zone|EXIT}` | Risk-weighted route |
| `POST` | `/v1/marshals/{id}/tasks` | Dispatch a task |
| `PATCH` | `/v1/tasks/{id}` | Marshal status transition |

### 11.3 Citizen, AI & governance

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/incidents` | Citizen/marshal report (multilingual free text) |
| `GET` | `/v1/incidents` | Clustered incidents for the portal |
| `POST` | `/v1/broadcast` | Generate + send multilingual announcement |
| `POST` | `/v1/copilot/message` | Copilot turn (**SSE stream**) |
| `GET` | `/v1/reports/after-action/{incident_id}` | Generated report |
| `GET` | `/v1/audit?from=&to=` | Hash-chained ledger |
| `GET` | `/v1/privacy/status` | Live k-anon suppressions + DP budget consumed |
| `POST` | `/v1/sim/control` | Start/pause/seek/speed the scenario replay (**demo control**) |

`/v1/sim/control` matters more than it looks — it lets you scrub the demo to the exact
moment you need while recording, and re-record a take without waiting 21 minutes.
**Build it on Day 1.**

### 11.4 WebSocket event types

```jsonc
{ "type": "tick",         "ts": "...", "zones": [ZoneState] }
{ "type": "alert",        "alert": { "zone_id", "level", "crs", "ttc_min",
                                     "drivers", "confidence", "corroborated_by" } }
{ "type": "recommendation", "zone_id": "Z05", "options": [ ... ] }
{ "type": "action",       "action": { ... }, "approved_by": "...", "predicted": { ... } }
{ "type": "incident",     "incident": { ... } }
{ "type": "broadcast",    "broadcast": { ... } }
{ "type": "sim",          "state": "running", "t_min": 21.5, "speed": 4 }
```

### 11.5 Core data model

| Entity | Key fields |
|---|---|
| `Observation` | §5.1 — the universal sensor contract |
| `ZoneState` | zone_id, ts, ρ, ρ̇, v̄, σ²ᵥ, ∇·v, κ, J, Q, P, crs, level, ttc_min, confidence, drivers{}, sources[] |
| `Alert` | id, zone_id, level, crs, ttc_min, drivers, corroborated_by[], opened_at, closed_at, state |
| `Incident` | id, zone_id, category, severity, reported_by_role, raw_text, lang, cluster_id, corroboration_count, status |
| `Intervention` | id, action_type, params, predicted{Δpeak_P, ΔTTC, Δexposed}, actual{}, approved_by, approved_at |
| `Task` | id, marshal_id, zone_id, instruction, urgency, status, issued_at, completed_at |
| `Broadcast` | id, zone_ids[], severity, languages{}, approved_by, sent_at, recipients_est |
| `AuditEntry` | seq, ts, actor, event_type, payload_hash, **prev_hash**, hash |

**Ledger integrity:** `hash = SHA256(seq ‖ ts ‖ actor ‖ event_type ‖ payload_hash ‖ prev_hash)`.
A `GET /v1/audit/verify` endpoint walks the chain and returns `{"intact": true, "entries": n}`.
That is roughly 25 lines of code and it converts "we log things" into "the record is
tamper-evident" — a meaningful claim when automated recommendations influence public-safety
decisions that may later be reviewed by an inquiry.

---

## 12. Privacy, ethics & compliance

The rubric allocates 10% here, but the real leverage is larger: a crowd-safety system that
reads as surveillance is a system that does not get deployed, and judges know it.

### 12.1 Design principles

1. **Anonymity by construction, not by promise.** The schema has no field capable of
   identifying a person. There is no code path that could leak identity, because identity
   is never represented.
2. **Aggregate-only.** The system counts and forecasts. It never tracks, recognises,
   or re-identifies.
3. **Edge-first.** Location→zone resolution happens on the phone. Frame→number conversion
   happens at the camera. Raw data does not traverse the network.
4. **No biometrics, ever.** No face detection, no gait analysis, no person re-ID. Not
   disabled — **not present in the codebase**. Say this precisely; it is checkable.
5. **Human-in-the-loop.** No autonomous action. Every recommendation requires approval.
6. **Auditable.** Hash-chained ledger of every automated recommendation and human decision.

### 12.2 Controls matrix

| Risk | Control | Evidence |
|---|---|---|
| Individual tracking via location | On-device point-in-polygon; no coordinates in schema; server rejects payloads containing them | `apps/api/schemas.py`, `apps/mobile/lib/geo.ts` |
| Re-identification via device ID | Ephemeral random IDs rotated every 15 min; used only for per-tick dedupe, never persisted | `apps/api/privacy.py` |
| Inference from small-population zones | k-anonymity suppression, k = 5 | `privacy.py::kanon_gate` |
| Membership inference from counts | Laplace DP, ε = 1.0, Δf = 1 (σ ≈ 1.41 persons) | `privacy.py::dp_noise` |
| Facial identification from CCTV | Frames processed in memory and discarded; only numeric observations emitted; no face model loaded | `apps/vision/worker.py` |
| Indefinite retention | Raw 24 h, anonymised series 30 d, ledger 1 y; automated purge job | `store.py::purge` |
| Automated decisions without recourse | Human approval mandatory; full factor decomposition shown; tamper-evident audit trail | `interventions.py`, `ledger.py` |
| Function creep (safety data → policing) | Purpose limitation stated in consent; no identity data exists to repurpose | `PRIVACY_AND_COMPLIANCE.md` |

### 12.3 DPDP Act 2023 alignment

India's **Digital Personal Data Protection Act, 2023** governs personal data. The
architectural point worth making clearly: **CrowdShield's operational data is not personal
data.** Zone-level counts with DP noise, k-anonymity suppression, and rotating ephemeral
identifiers are anonymised aggregates. We nonetheless apply the Act's principles as a
design floor:

| DPDP principle | Implementation |
|---|---|
| Notice & consent | Plain-language first-launch screen; equally weighted "Alerts only" option |
| Purpose limitation | Data used solely for real-time crowd safety; stated in notice and enforced by schema |
| Data minimisation | Zone ID + motion class only. No name, phone, email, device ID, or coordinates |
| Storage limitation | 24 h / 30 d / 1 y tiers with an automated purge job |
| Withdrawal of consent | One toggle; sensing stops immediately; alerts continue |
| Security safeguards | TLS in transit; no personal data at rest to breach |
| Grievance redressal | Contact route in the app's Privacy screen |

Write §12 into `docs/PRIVACY_AND_COMPLIANCE.md` as a standalone checklist — the
deliverables list names "compliance checks" explicitly, and a dedicated document is the
cleanest way to be seen satisfying it.

---

## 13. Phase plan

**Total budget: 5 days × ~11 h ≈ 55 h.** Each phase states its time-box, its exit gate
(binary — it passed or it did not), and its cut-line (what you drop if the gate is at
risk). The gates are what keep a solo build honest.

### Phase overview

| Phase | When | Hours | Theme | Exit gate |
|---|---|---|---|---|
| **P0** | Day 1 · 09:00–13:00 | 4 | Foundations & walking skeleton | Both surfaces render live data from the server |
| **P1** | Day 1 · 14:00–20:00 | 6 | Digital twin & crowd simulator | 45 min scenario animates end to end with replay control |
| **P2** | Day 2 · 09:00–14:00 | 5 | Risk engine & alerting | A corroborated, explained alert fires ~8 min before criticality |
| **P3** | Day 2 · 15:00–20:00 | 5 | Multi-modal sensing & fusion | Video + phone + sim all feed one fused zone state |
| **P4** | Day 3 · 09:00–20:00 | 11 | Command portal | Full control room UI, demo-grade |
| **P5** | Day 4 · 09:00–14:00 | 5 | Intervention engine | Ranked counterfactuals; approve one and watch risk fall |
| **P6** | Day 4 · 15:00–20:00 | 5 | AI layer | Voice copilot, multilingual broadcast, incident summaries |
| **P7** | Day 5 · 09:00–14:00 | 5 | Companion completion & privacy hardening | Full citizen + marshal flows, offline mode, privacy centre |
| **P8** | Day 5 · 15:00–22:00 | 7 | Deliverables & submission | All four mandatory deliverables packaged and submitted |

**Daily ritual — non-negotiable, 20 min at the end of every day:**
commit and push · verify `main` still demos · append to `docs/` · update the deck outline ·
write tomorrow's first task on a sticky note.

---

### Phase 0 — Foundations & walking skeleton
**Day 1 · 09:00–13:00 · 4 h**

The goal is not features. It is to make every subsequent phase an *edit* rather than a
*creation*, and to put both mandatory deliverables on the board within four hours.

| # | Task | Est. |
|---|---|---|
| 0.1 | Repo, monorepo layout (§3.3), `.env`, README stub | 20 m |
| 0.2 | **`schemas.py` — freeze `Observation`, `ZoneState`, `Alert`** | 40 m |
| 0.3 | Hand-draw `mela-ground.twin.json`: 14 zones, 22 edges, 6 gates, 4 exits (use geojson.io) | 60 m |
| 0.4 | FastAPI app: `/v1/twin`, `/v1/state`, `WS /v1/stream`, 2 s tick loop emitting stubbed state | 50 m |
| 0.5 | Dashboard: Vite+React+Tailwind, MapLibre, render zone polygons, WS hook, colour by stub risk | 60 m |
| 0.6 | Mobile: Expo init, expo-router, `react-native-maps`, fetch `/v1/twin`, render zones, poll `/v1/state` | 40 m |

**Exit gate:** change a number on the server → the polygon changes colour on **both** the
browser and a physical phone, live.

**Cut-line:** if 0.3 overruns, ship 8 zones instead of 14. Geometry detail is not scored;
a broken skeleton on Day 1 is fatal.

> **Why the mobile app on Day 1.** It is a mandatory deliverable and mandatory outranks
> excellent. A skeleton app that exists on Day 1 and improves for four days cannot be
> lost to a Day 5 overrun. This single sequencing decision removes the largest
> disqualification risk in the plan.

---

### Phase 1 — Digital twin & crowd simulator
**Day 1 · 14:00–20:00 · 6 h**

The simulator is the demo's engine and a bonus deliverable in its own right.

| # | Task | Est. |
|---|---|---|
| 1.1 | `twin.py`: load JSON into NetworkX; zone/edge/gate accessors; capacity computations | 45 m |
| 1.2 | `sim/engine.py`: CTM step (`min(demand, supply, capacity)`) over the graph | 120 m |
| 1.3 | Scenario loader + `darshan-surge.yaml` (§5.4) with the scripted barricade collapse | 60 m |
| 1.4 | Simulator emits `Observation` (`modality="sim"`) into `/v1/observations` — **same door as every other lane** | 30 m |
| 1.5 | `/v1/sim/control`: start/pause/seek/speed(1×–16×) + dashboard transport bar | 60 m |
| 1.6 | Particle flow rendering on the map, derived from zone-level CTM flows | 45 m |

**Exit gate:** press play → 42,000 synthetic people flow through the venue over 45 min of
sim time at 8× speed; Z05 visibly congests around t≈21 min; seek back to t=15 and replay.

**Cut-line:** drop 1.6 (particles). It is the best-looking 45 minutes in the build, but it
is cosmetic — if Phase 1 is late, defer it to Phase 4 and cut it entirely if Phase 4 is late.

**Risk:** CTM tuning can rabbit-hole. Time-box calibration to 30 minutes. It needs to look
plausible and produce a congestion event, not to be publishable.

---

### Phase 2 — Risk engine & alerting
**Day 2 · 09:00–14:00 · 5 h**

The intellectual core. Do not rush it and do not let the UI distract you.

| # | Task | Est. |
|---|---|---|
| 2.1 | `risk.py`: ρ, ρ̇ (60 s regression), v̄, σ²ᵥ, ∇·v, κ, J, Q per zone per tick | 75 m |
| 2.2 | Pressure `P = ρ·σ²ᵥ`; CRS logistic (§6.3) **with per-factor contributions returned** | 60 m |
| 2.3 | Risk levels + hysteresis (escalate at T, de-escalate at T−8 after 60 s) | 30 m |
| 2.4 | TTC: Holt trend estimator + CTM forward-propagation estimator; take the pessimistic min | 75 m |
| 2.5 | `alerting.py`: persistence (3 ticks) + corroboration gate + alert lifecycle | 45 m |
| 2.6 | Ring-buffer history + `/v1/zones/{id}/history` | 15 m |

**Exit gate:** running `darshan-surge`, an alert fires at roughly t≈21 min reading
*"Z05 · CRS 84 · critical in 8 min"*, and its factor decomposition sums to 100% and is
dominated by turbulence and compression — **not** by raw density.

**Cut-line:** if 2.4 overruns, ship the Holt trend estimator alone and add twin-propagation
in Phase 5 (the CTM forward-sim is built there anyway). Lead time drops to ~3 min for now.

**Do this before you leave the phase:** run `busy-but-safe.yaml` for 2 hours of sim time and
count false positives. Tune the gate until it reads zero. **Write the number down** — it is
a slide, and it is the payoff for building two sensing lanes.

---

### Phase 3 — Multi-modal sensing & fusion
**Day 2 · 15:00–20:00 · 5 h**

Both lanes, per the scope decision. This is the highest-risk phase; the 18:00 checkpoint
is mandatory.

| # | Task | Est. |
|---|---|---|
| 3.1 | `privacy.py`: ephemeral ID rotation, k-anon gate (k=5), Laplace DP (ε=1.0), coordinate rejection | 45 m |
| 3.2 | `fusion.py`: weighted per-zone fusion, staleness decay, `zone_confidence`, `modalities_agree` | 60 m |
| 3.3 | **Lane B** `vision/`: video loop → YOLO11n count → zone polygons via homography | 75 m |
| 3.4 | **Lane B** `flow.py`: Farnebäck → floor-plane `v̄`, `σ²ᵥ`, `∇·v` → `Observation` | 60 m |
| 3.5 | **Lane A** mobile: `expo-location` + `expo-sensors` → on-device zoning + motion class → POST | 60 m |
| 3.6 | Dashboard: per-zone source badges + confidence indicator | 20 m |

**⏱ Mandatory checkpoint — 18:00.** If 3.3/3.4 are not emitting valid observations, **stop**.
Commit what works, label it "Lane B — partial", and spend the remaining time on 3.5/3.6.
Do not carry CV debt into Day 3.

**Exit gate:** the dashboard shows Z05 fed by `cam-east-corridor` **and** `mesh` **and**
`sim`, with a fused confidence above 0.9, and the alert banner reads
*"corroborated by 2 modalities"*.

**Cut-line ladder** (apply in order):
1. Drop 3.4 (optical flow) → vision contributes count only; mesh supplies dynamics
2. Drop 3.3 entirely → mesh + sim only; keep the vision adapter as documented architecture
3. Drop 3.5's real-device path → simulator emits `modality="mesh"` observations instead

Even at rung 3 the fusion architecture is intact and demonstrable. That is the point of
building it this way.

---

### Phase 4 — Command portal
**Day 3 · 09:00–20:00 · 11 h**

The full day on the dashboard. It carries 20% of the score directly (user friendliness)
and it is what the judges look at for most of the video.

| # | Task | Est. |
|---|---|---|
| 4.1 | Layout shell: header status bar, map pane, right rail, bottom feed (§9.1) | 60 m |
| 4.2 | Map layers with a toggle group: risk fill · density heat · flow arrows · particles · camera pins | 90 m |
| 4.3 | Risk Board: zones ranked by CRS, level chips, TTC countdown, confidence | 60 m |
| 4.4 | Zone drill-down: metric tiles, pressure chart with actual-vs-forecast overlay, **driver decomposition stacked bar**, source badges | 120 m |
| 4.5 | Alert cards: slide-in, severity styling, corroboration line, dismiss/acknowledge | 60 m |
| 4.6 | Live feed: unified stream of sensor events, incidents, actions, broadcasts | 45 m |
| 4.7 | **Analytics view**: gate throughput, arrival profile, capacity utilisation, dwell (Recharts) | 75 m |
| 4.8 | **Incidents view**: clustered reports, status workflow, map linkage | 60 m |
| 4.9 | **Reports view** scaffold + **Audit view** (ledger table + `verify` badge) | 60 m |
| 4.10 | **Privacy view**: live k-anon suppressions, DP budget, "what we collect / never collect" | 45 m |
| 4.11 | Visual polish: dark theme, typography, motion, empty states, loading states | 75 m |

**Exit gate:** an outsider can be sat in front of the screen and, with no explanation,
correctly identify which zone is dangerous, how long until it is critical, and why.

**Cut-line:** 4.7 → 4.8 → 4.10 in that order of sacrifice. But **never cut 4.4** — the
driver decomposition is the visual proof of the entire technical thesis, and **never cut
4.10** — the privacy view is a whole scoring criterion made visible for 45 minutes of work.

**Guard against the classic trap:** it is 09:00 and you have a beautiful risk engine, so
you will want to make the map perfect. Set a timer per task. A dashboard that does eleven
things at 80% beats one that does four at 100%, because the video shows breadth.

---

### Phase 5 — Intervention engine
**Day 4 · 09:00–14:00 · 5 h**

The single highest-scoring feature in the build. Guard this time.

| # | Task | Est. |
|---|---|---|
| 5.1 | `interventions.py`: enumerate legal actions from current twin state (§7.1) | 45 m |
| 5.2 | Counterfactual runner: CTM forward-sim per candidate, 15 min horizon, parallel over candidates | 75 m |
| 5.3 | Ranking function + top-3 pairwise combinations (§7.2) | 45 m |
| 5.4 | `POST /v1/interventions/apply`: mutate twin, dispatch tasks, trigger broadcast, write ledger | 45 m |
| 5.5 | Recommendation cards in the right rail with Δ metrics and a Preview action | 60 m |
| 5.6 | **Preview mode**: overlay the counterfactual risk curve on the live chart before approving | 45 m |
| 5.7 | Risk-weighted A* safe routing (`/v1/routes/safe`) | 45 m |

**Exit gate:** at t≈21 min the system proposes three ranked actions with predicted deltas;
click Approve on ①; the twin reconfigures; the forecast curve bends down; Z05 returns to
Amber within the predicted window.

**Cut-line:** drop 5.6 (preview overlay) then 5.3's pairwise combinations (rank single
actions only). Never cut 5.2 — without the counterfactual there is no D3, and D3 is why
this submission wins the 40%.

---

### Phase 6 — AI layer
**Day 4 · 15:00–20:00 · 5 h**

Four bonus features for five hours. The best return in the schedule.

| # | Task | Est. |
|---|---|---|
| 6.1 | Anthropic client, cached venue-brief system prompt, `effort` config per call site | 30 m |
| 6.2 | `ai/tools.py`: six copilot tools (§8.1); state-changing tools return **proposals**, never effects | 60 m |
| 6.3 | `ai/copilot.py`: `tool_runner` loop + `POST /v1/copilot/message` as SSE | 60 m |
| 6.4 | Copilot panel in dashboard: streaming text, tool-call trace, proposal→approve buttons | 60 m |
| 6.5 | **Voice**: Web Speech API push-to-talk in, `speechSynthesis` out | 45 m |
| 6.6 | `ai/broadcast.py`: structured multilingual output, 8 languages, panic-avoidance prompt | 45 m |
| 6.7 | `ai/reports.py`: incident normalisation + clustering; after-action report (streamed) | 60 m |

**Exit gate:** hold the mic button, say *"What's happening at Gate 3 and what should I do?"*,
and get a spoken answer that cites real live numbers, proposes a real intervention, and
offers an approve button that actually executes it.

**Cut-line:** 6.7's after-action report → 6.5's voice → 6.4's tool-call trace. Keep 6.6
(multilingual) regardless: it is named in the problem statement, it is visible on a phone
screen in the video, and it is 45 minutes.

**Watch for:** the copilot inventing numbers. Its system prompt must forbid stating any
metric it has not fetched via a tool, and the panel should render tool calls visibly so the
audience can see it is reading real state, not confabulating. That visible trace is itself
a trust feature worth demoing.

---

### Phase 7 — Companion completion & privacy hardening
**Day 5 · 09:00–14:00 · 5 h**

The app has existed since Day 1 and has been accreting. Today it becomes a product.

| # | Task | Est. |
|---|---|---|
| 7.1 | Visitor Home + Map polish: your-zone status card in your language, live wait estimates | 45 m |
| 7.2 | Safe Route screen: call `/v1/routes/safe`, draw polyline, show the *reason* for the detour | 60 m |
| 7.3 | Push notifications (`expo-notifications`): zone-scoped, multilingual, deep-link to route | 45 m |
| 7.4 | Report screen: category grid, optional photo, auto zone-tag, offline queue | 45 m |
| 7.5 | Marshal role: task inbox, status transitions, zone brief with upstream pressure | 60 m |
| 7.6 | Consent flow (§10.4) + Privacy screen | 30 m |
| 7.7 | Offline mode: `expo-sqlite` twin cache, staleness banner, queued report flush | 45 m |
| 7.8 | Language switcher (8 languages) + device-locale default | 20 m |

**Exit gate:** on a real phone in airplane mode, the map renders, your zone resolves, and a
cached safe-exit route displays with an honest staleness banner. Re-enable the network and
a queued incident report flushes to the portal.

**Cut-line:** 7.7 (offline) then 7.5's roster. Never cut 7.6 — the consent and privacy
screens are 30 minutes and they are literally 10% of the rubric.

---

### Phase 8 — Deliverables & submission
**Day 5 · 15:00–22:00 · 7 h**

All four mandatory deliverables. Missing any one is disqualification, so this phase has no
cut-line — it has a completion order, hardest-to-recover first.

| # | Task | Est. | Deliverable |
|---|---|---|---|
| 8.1 | **Feature freeze.** No new code. Bug-fix only. Rehearse the demo end to end 3× | 45 m | — |
| 8.2 | **Architecture diagram**: the §3.1 dataflow, drawn properly (Excalidraw or Mermaid), showing data flow, modules, and third-party APIs | 60 m | ✅ Mandatory |
| 8.3 | **Documentation**: `ARCHITECTURE.md`, `TECH_CHOICES.md`, `PRIVACY_AND_COMPLIANCE.md`, `API.md` (from OpenAPI), README with run instructions | 75 m | ✅ Mandatory |
| 8.4 | **Source code**: clean history, remove secrets, `.env.example`, verify a clean clone runs | 30 m | ✅ Mandatory |
| 8.5 | **Pitch deck** — 10 slides (§15) | 90 m | ✅ Mandatory |
| 8.6 | **Demo video** — record + edit to ~3 min (§14) | 90 m | ✅ Mandatory |
| 8.7 | Submission package, final checklist, submit **with time to spare** | 30 m | — |

**Start the deck on Day 4 evening, not Day 5.** Slides 1–4 (problem, solution, innovation,
architecture) are all derivable from this PRD and need no working software. Drafting them
during Phase 6's API-wait cycles buys back an hour on the tightest day of the build.

**Record the video against a local build**, not a deployed one. Network flakiness during a
take costs more time than any deployment convenience saves. Have the deployed URL in the
README for judges who want to click.

---

## 14. Demo video script (~3:00)

The video is worth disproportionate marks because it is how most judges will experience
the product. Script it, record it in segments, narrate over a clean screen capture.

| Time | Visual | Narration |
|---|---|---|
| 0:00–0:12 | Headlines: 120+ deaths 2024, 110+ 2025 | "Every year India loses hundreds of lives to crowd stampedes. Not because nobody was watching — but because watching is not predicting." |
| 0:12–0:30 | Command opens. Venue map, 42,180 people, all green | "This is CrowdShield. A live digital twin of a festival ground. Forty-two thousand people, fourteen zones, all safe — right now." |
| 0:30–0:48 | Split: phone-mesh panel · camera panel | "Two sensors. Every attendee's phone, reporting only which *area* it is in — never who, never where exactly. And any camera already on site, sending numbers, never images." |
| 0:48–1:05 | Z05 amber. Pressure chart rising, divergence going negative | "Density at the East Corridor is climbing. But density is not what kills people. **This** is —" *(pressure curve)* "— crowd turbulence, and compression. The corridor is being squeezed from both ends." |
| 1:05–1:22 | 🔴 ALERT: CRS 84 · critical in 8 min · drivers bar · "corroborated by 2 modalities" | "Eight minutes of warning. And CrowdShield shows exactly why: turbulence, compression, counterflow. Confirmed independently by camera and phone-mesh — which is how we avoid crying wolf." |
| 1:22–1:40 | Operator holds mic: *"What's happening at Gate 3 and what are my options?"* Copilot answers aloud | "The commander just asks." |
| 1:40–2:00 | Three ranked interventions with deltas; hover ① shows the counterfactual curve | "And here is what nobody else does. CrowdShield doesn't just say *act* — it simulates **every** option on the twin and shows you which one actually works. One-way the corridor and open Exit 3: peak pressure down forty-one percent, eleven more minutes, thirty-four hundred fewer people at risk." |
| 2:00–2:18 | Approve. Twin reconfigures. Risk curve bends down. Phone buzzes: Hindi alert + route. Marshal phone: task | "Approved. The gates change, the twin re-forecasts — and in the same second, three thousand phones get a calm message in their own language with the safest way out. Eight marshals get their assignment." |
| 2:18–2:32 | Z05: Red → Orange → Amber. Actual curve tracks predicted | "Risk falls. And the actual outcome is measured against the prediction, so the system is accountable for what it told you." |
| 2:32–2:44 | Privacy view. After-action report generating. Audit ledger `intact ✓` | "All of it without knowing a single person's identity. No faces. No tracking. No coordinates. Just counts, differential privacy, and a tamper-evident record of every decision." |
| 2:44–3:00 | Logo | "CrowdShield. Ten minutes of warning is the difference between a crowd and a catastrophe." |

**Production notes**

- Use `/v1/sim/control` to seek to t=19 min and run at 2× so the tension builds fast.
- Record the phone with a screen recorder, composited into the corner — not a camera
  pointed at a handset.
- Narrate over the top; do not record live audio at your desk.
- Subtitle everything. Judges may watch muted.
- Keep it under 3:00. Discipline reads as confidence.

---

## 15. Pitch deck outline (10 slides max)

| # | Slide | Content |
|---|---|---|
| 1 | **The 10-minute gap** | 120+ / 110+ deaths. One line: existing systems detect; they do not predict. |
| 2 | **CrowdShield** | The one-sentence pitch + the three surfaces in one image |
| 3 | **Density doesn't kill. Pressure does.** | The technical thesis: `P = ρ·σ²ᵥ`, ∇·v, with the two-crowds comparison. *This is your differentiation slide — spend the most time on it.* |
| 4 | **No new hardware** | Phone-mesh + existing cameras. Deployable at a village mela and at a stadium. |
| 5 | **Predict → Prescribe** | The counterfactual engine. Screenshot of ranked interventions with deltas. |
| 6 | **Architecture** | The §3.1 diagram, simplified. Three lanes → one schema → one brain → three surfaces. |
| 7 | **The full loop** | Alert → recommend → approve → 3,000 phones in 8 languages → marshals dispatched → risk falls. |
| 8 | **Privacy by construction** | What we never collect. DP + k-anon + on-device zoning + zero biometrics + DPDP mapping. |
| 9 | **It works** | Numbers: 8.4 min mean lead time · 0 false alarms in 2 h benign replay · <500 ms tick · 42k agents · CPU-only. |
| 10 | **Roadmap & honesty** | What is built vs. what is next (drone feeds, BLE mesh for indoor, IVR for feature phones, multi-venue). Naming your limits builds trust. |

Slide 9 requires you to have measured these. **Measure them in Phase 2 and Phase 5 and
write them down when you measure them** — do not try to reconstruct numbers at 21:00 on
Day 5.

---

## 16. Success metrics & acceptance criteria

| Metric | Target | Measured by |
|---|---|---|
| Alert lead time (mean, over 5 scenario runs) | ≥ 5 min, target 8–10 min | Alert timestamp vs. first Orange crossing in `darshan-surge` |
| False alarms | 0 over 2 h of `busy-but-safe.yaml` | Alert count on the benign replay |
| Tick latency (fuse + risk + broadcast, 14 zones) | < 500 ms | Server timing log |
| Dashboard update latency | < 1 s from tick | WS timestamp delta |
| Alert → phone push | < 5 s | Wall clock on a real device |
| Counterfactual sweep (~20 candidates, 15 min horizon) | < 3 s | API timing |
| Vision worker throughput | ≥ 10 FPS, 640 px, CPU | Worker log |
| Simulated population | ≥ 40,000 agents | Scenario config |
| Copilot first token | < 3 s | SSE timing |
| Languages supported | 8 | Broadcast output |
| Zones with ≥2-modality corroboration | ≥ 3 | Fusion state |

---

## 17. Risk register

| # | Risk | P | Impact | Mitigation | Trigger |
|---|---|---|---|---|---|
| R1 | **Both sensing lanes overrun (§2.2)** | High | Schedule collapse | One schema, one endpoint, thin adapters. Three-rung cut ladder in Phase 3 | CV not emitting by 18:00 Day 2 |
| R2 | Dashboard perfectionism eats Day 3 | High | Phases 5–6 lost | Per-task timers; breadth beats polish; cut order pre-agreed | Any Phase 4 task 30 min over |
| R3 | CTM calibration rabbit-hole | Med | Day 1 overrun | 30 min calibration box. Plausible ≠ publishable | 1.2 exceeds 150 min |
| R4 | Video/deck squeezed on Day 5 | Med | **Disqualification** | Freeze at 15:00 Day 5; draft slides 1–4 on Day 4 evening; deliverables have no cut-line | Any Phase 8 task starts late |
| R5 | Live demo fails while recording | Med | Rework | Record local, not deployed; segment the recording; `/v1/sim/control` enables instant re-takes | — |
| R6 | Copilot hallucinates metrics | Med | Credibility loss on camera | Tools-only-facts system prompt; render the tool-call trace visibly | Any demo rehearsal shows a wrong number |
| R7 | Expo Go / `react-native-maps` platform friction | Med | Mobile deliverable at risk | Discovered in Phase 0, not Day 5. Fallback: SVG venue map instead of a map SDK | Map not rendering by end of Phase 0 |
| R8 | YOLO undercounts in dense video | Med | Weak CV numbers | Documented saturation handling (§5.3): lower `count` confidence, keep flow confidence | Counts implausible vs. visual |
| R9 | Scope creep into "one more feature" | High | Everything else | MoSCoW is frozen. Anything new goes in the Roadmap slide, not the repo | — |
| R10 | Anthropic API latency during demo | Low | Awkward pause | Pre-warm with a cached system prompt; keep one pre-generated broadcast as a fallback take | — |

---

## 18. Questions for the "Ask the Experts" Q&A

Round 2 includes a live Q&A. Go in with questions ready — they cost nothing and can save
a day of misdirected work.

1. Does "working prototype" require a deployed public URL, or is a local demo plus source
   code acceptable?
2. Is the mobile app expected to be installable (APK / TestFlight), or is Expo Go
   acceptable for judging?
3. Does "reporting portal" mean the live command dashboard, an incident-reporting/analytics
   portal, or both? *(We are building both — but confirming lets us weight them.)*
4. Is simulated / synthetic crowd data acceptable for the demo, given that real large-crowd
   data is not obtainable in five days?
5. Are third-party AI APIs (e.g. Anthropic, cloud vision) permitted, and must costs stay
   within a stated budget?
6. Is the 10-slide pitch deck limit inclusive of title and thank-you slides?
7. Is there a maximum length for the demo video?
8. What is the exact submission format and deadline timezone?
9. Will judges run the code themselves, or evaluate from the video and deck?
10. Are pre-existing open-source components (YOLO, OpenCV, MapLibre) acceptable under the
    "original work only" rule, with attribution?

Question 10 matters most. Get it answered and record the answer.

---

## 19. Definition of Done

The submission is complete when every row is checked.

**Mandatory deliverables**

- [ ] Working mobile app (Companion) — visitor + marshal roles, runs on a real device
- [ ] Working reporting portal (Command) — live command view **and** reports/analytics
- [ ] Architecture diagram showing data flow, modules, and third-party APIs
- [ ] Source code — clean clone runs from README, no secrets committed
- [ ] Pitch deck, ≤ 10 slides
- [ ] Demo video
- [ ] Documentation — tech choices, assumptions, **compliance checks**

**Functional**

- [ ] Digital twin loads and renders on both surfaces
- [ ] All three sensing lanes emit through `/v1/observations`
- [ ] Fusion produces per-zone confidence and modality agreement
- [ ] Risk engine computes ρ, P, ∇·v, κ, CRS, TTC with factor decomposition
- [ ] Corroboration-gated alert fires with ≥5 min lead time
- [ ] Counterfactual engine returns ≥3 ranked interventions with predicted deltas
- [ ] Approving an intervention reconfigures the twin and measurably reduces forecast risk
- [ ] Multilingual broadcast reaches a real phone in ≥3 languages
- [ ] Marshal task dispatch reaches a real phone
- [ ] Copilot answers a voice question using live state via tool calls
- [ ] Safe-route returns a risk-weighted path that differs from the shortest path
- [ ] Incident report submits from the app and appears in the portal

**Privacy & ethics**

- [ ] No coordinates, device IDs, or images anywhere in the server data model
- [ ] k-anonymity suppression demonstrably active (visible in the Privacy view)
- [ ] DP noise applied to published counts, ε documented
- [ ] Consent flow with a functional "Alerts only" mode
- [ ] Audit ledger verifies intact
- [ ] `PRIVACY_AND_COMPLIANCE.md` with the DPDP mapping and controls matrix

**Measured for slide 9**

- [ ] Mean alert lead time recorded
- [ ] False-alarm count on the benign replay recorded
- [ ] Tick latency recorded
- [ ] Counterfactual sweep time recorded

---

## 20. Post-hackathon roadmap (slide 10)

Naming the limits is a credibility move, not a weakness.

| Horizon | Item |
|---|---|
| Next | BLE-scan density for indoor venues where GPS fails; IVR + SMS fallback for feature phones |
| Next | Learned residual model on top of the analytic risk score, trained on accumulated real deployments |
| Then | Drone and body-cam feeds as additional Lane B sources |
| Then | Multi-venue tenancy with a district-level rollup view for administration |
| Then | Federated calibration — venues share model parameters, never data |
| Later | Integration with state emergency-response and police dispatch systems |

---

## Appendix A — References

| Concept | Source |
|---|---|
| Crowd pressure `P = ρ·Var(v)`, turbulence onset ≈ 0.02 s⁻² | Helbing, Johansson & Al-Abideen (2007), *Dynamics of crowd disasters: An empirical study*, Physical Review E |
| Cell Transmission Model | Daganzo (1994), *The cell transmission model: A dynamic representation of highway traffic* |
| Level of Service, density thresholds | Fruin, *Pedestrian Planning and Design* (1971), and subsequent crowd-safety practice |
| Specific flow ≈ 1.3 persons/m/s | Standard pedestrian-flow planning guidance |
| Differential privacy, Laplace mechanism | Dwork & Roth, *The Algorithmic Foundations of Differential Privacy* |
| Dense optical flow | Farnebäck (2003), *Two-frame motion estimation based on polynomial expansion* |
| Regulatory | Digital Personal Data Protection Act, 2023 (India) |

## Appendix B — Configuration constants

Every one of these lives in `config.yaml`, not in code. Operator-tunable calibration is a
feature, and judges notice hardcoded magic numbers.

```yaml
risk:
  rho_crit: 5.0           # p/m² — Red threshold
  p_crit: 0.02            # s⁻²  — Helbing turbulence onset
  divergence_ref: 0.5     # s⁻¹  — normalisation for compression term
  rate_ref: 1.0           # p/m²/min — normalisation for ρ̇
  weights: { density: 1.6, pressure: 2.2, compression: 1.8,
             counterflow: 1.2, rate: 1.0, jostle: 0.8 }
  bias: 4.0
levels:      { green: 29, amber: 54, orange: 74, red: 89 }
alerting:
  persistence_ticks: 3
  hysteresis_drop: 8
  min_deescalate_seconds: 60
  single_modality_confidence: 0.85
  ttc_alert_minutes: 10
privacy:
  k_anonymity: 5
  dp_epsilon: 1.0
  id_rotation_minutes: 15
  retention: { raw_hours: 24, series_days: 30, ledger_days: 365 }
twin:
  specific_flow: 1.3      # persons / m / s
  walking_speed: 1.34     # m/s
routing:    { alpha_risk: 3.0, beta_counterflow: 1.5, gamma_queue: 1.0 }
simulation: { tick_seconds: 2, horizon_minutes: 15 }
```

---

*End of document.*
