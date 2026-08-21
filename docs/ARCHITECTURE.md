# CrowdShield — Architecture

> Deliverable 8.2/8.3. The diagram below is the submitted architecture diagram:
> data flow, modules, and third-party APIs. Everything in it is code that
> exists in this repository — there are no planned boxes.

---

## 1. The shape of it, in one paragraph

Three independent sensing lanes — the phones in people's pockets, whatever
cameras are already on site, and a crowd simulator — **all emit the same
`Observation` object into the same endpoint**. A privacy gate anonymises before
anything is stored, fusion merges per zone with a confidence weight, the risk
engine scores crush risk from crowd *physics* rather than headcount, and an
alert gate refuses to fire on one modality alone. Everything downstream —
forecasting, the counterfactual intervention engine, risk-weighted routing, the
AI copilot — reads the same digital twin, and every automated recommendation
and human decision is written to a hash-chained ledger. Two surfaces consume
it: a control-room web portal over WebSocket, and a phone app that keeps
working when the network does not.

---

## 2. The architecture diagram

```mermaid
%%{init:{"theme":"base","themeVariables":{"background":"#0b0f14","primaryColor":"#101826","primaryTextColor":"#e3ebf7","primaryBorderColor":"#5b8def","lineColor":"#8fa0b5","fontSize":"14px","clusterBkg":"#0d1219","clusterBorder":"#2b3849","edgeLabelBackground":"#141c26","tertiaryColor":"#0d1219","tertiaryTextColor":"#9fb0c4"},"flowchart":{"curve":"basis","nodeSpacing":45,"rankSpacing":55}}}%%
flowchart TB
    classDef lane   fill:#0e2a20,stroke:#3ddc84,color:#dff5e9
    classDef gate   fill:#2a1114,stroke:#eb5757,color:#f9e5e7
    classDef core   fill:#101826,stroke:#5b8def,color:#e3ebf7
    classDef twin   fill:#1d1630,stroke:#a78bfa,color:#ece5fb
    classDef led    fill:#1a2430,stroke:#7f8ea3,color:#dfe7f0
    classDef surf   fill:#2a1f0e,stroke:#f2994a,color:#f8ecdd
    classDef ext    fill:#26102a,stroke:#c96bd8,color:#f4e3f7
    classDef door   fill:#0f3038,stroke:#3ddc97,stroke-width:3px,color:#dff7f1

    subgraph LANES["SENSING LANES · three sources, one schema"]
        direction LR
        A["<b>A · Phone Mesh</b><br/>apps/mobile<br/>GPS → on-device point-in-polygon<br/>accelerometer → motion class<br/><i>raw GPS never transmitted</i>"]
        B["<b>B · Vision Edge</b><br/>app/vision/ · separate process<br/>YOLO11n → count<br/>Farnebäck → v̄, σ²ᵥ, ∇·v<br/><i>frames never leave the edge</i>"]
        C["<b>C · Synthetic</b><br/>app/sim/<br/>Cell Transmission Model<br/>42,000 agents"]
    end

    MESHDOOR["POST /v1/mesh/reports<br/><i>raw phone reports · app/mesh.py aggregates</i>"]
    DOOR{{"<b>POST /v1/observations</b><br/>one Observation schema<br/><i>nothing downstream knows which lane sent it</i>"}}

    A --> MESHDOOR --> DOOR
    B --> DOOR
    C --> DOOR

    subgraph CORE["CROWDSHIELD CORE · FastAPI, 2 s tick"]
        direction TB
        PRIV["<b>PRIVACY GATE</b> · privacy.py<br/>k-anon k=5 · Laplace DP ε=1.0<br/>id rotation · coordinate rejection"]
        FUSE["<b>FUSION</b> · fusion.py<br/>per-zone weighted merge<br/>staleness decay · confidence · agreement"]
        RISK["<b>RISK ENGINE</b> · risk.py<br/>ρ, ρ̇, v̄, σ²ᵥ, ∇·v, κ, J, Q<br/>pressure P = ρ·σ²ᵥ<br/>CRS + factor decomposition · TTC"]
        GATE["<b>ALERT GATE</b> · alerting.py<br/>3-tick persistence<br/>≥2-modality corroboration · hysteresis"]
        TWIN["<b>DIGITAL TWIN</b> · twin.py + sim/<br/>NetworkX graph · 14 zones, 15 edges, 10 gates<br/>live state · CTM forward-sim"]
        IV["<b>INTERVENTION ENGINE</b><br/>interventions.py<br/>enumerate legal actions<br/>counterfactual CTM × N, 15 min<br/>rank by Δpressure, ΔTTC, Δexposed"]
        ROUTE["<b>ROUTING</b> · routing.py<br/>risk-weighted A* vs. shortest<br/>+ the reason they differ"]
        AIL["<b>AI LAYER</b> · ai/<br/>copilot · broadcast ×8 languages<br/>incident + after-action reports"]
        LED[("<b>AUDIT LEDGER</b> · ledger.py<br/>append-only SHA-256 hash chain")]

        PRIV --> FUSE --> RISK --> GATE --> TWIN
        TWIN --> IV
        TWIN --> ROUTE
        TWIN --> AIL
        IV -. "proposals only,<br/>never effects" .-> AIL
        IV --> LED
        AIL --> LED
        GATE --> LED
    end

    DOOR --> PRIV

    subgraph EXT["THIRD-PARTY APIs · none in the safety path"]
        direction LR
        ANTH["<b>Anthropic Messages API</b><br/>claude-opus-5<br/>tool_runner · parse · stream"]
        OR["<b>OpenRouter</b><br/>OpenAI-compatible<br/>free-model fallback"]
    end
    AIL -. "HTTPS · one, chosen by AI_PROVIDER" .-> ANTH
    AIL -. " " .-> OR

    subgraph SURF["SURFACES"]
        direction LR
        CMD["<b>CROWDSHIELD COMMAND</b> · apps/dashboard<br/>Vite · React · Tailwind · MapLibre<br/>live map · risk board · drill-down<br/>counterfactual preview · voice copilot<br/>analytics · incidents · reports · audit · privacy"]
        COMP["<b>CROWDSHIELD COMPANION</b> · apps/mobile<br/>Expo · React Native · expo-router<br/>visitor: zone, venue plan, safe route, alerts, report<br/>marshal: tasks, zone brief, roster<br/><i>offline: SQLite twin cache + report queue</i>"]
    end

    LED --> CMD
    ROUTE --> COMP
    GATE --> COMP
    TWIN --> CMD

    WEBSPEECH["Web Speech API<br/><i>browser-native, no key</i>"]
    EXPONOTIF["expo-notifications<br/><i>local, on-device, no push server</i>"]
    WEBSPEECH -.-> CMD
    EXPONOTIF -.-> COMP

    class A,B,C lane
    class PRIV,GATE gate
    class FUSE,RISK,IV,ROUTE,AIL core
    class TWIN twin
    class LED led
    class CMD,COMP surf
    class ANTH,OR,WEBSPEECH,EXPONOTIF ext
    class DOOR,MESHDOOR door

    style LANES fill:#0d1219,stroke:#2b3849,color:#9fb0c4
    style CORE  fill:#0d1219,stroke:#2b3849,color:#9fb0c4
    style EXT   fill:#0d1219,stroke:#2b3849,color:#9fb0c4
    style SURF  fill:#0d1219,stroke:#2b3849,color:#9fb0c4
```

*Rendered to [`assets/architecture.png`](assets/architecture.png) for the deck
and for anyone who wants it as an image; the Mermaid source is above and also
in [`assets/architecture.mmd`](assets/architecture.mmd), so the diagram is
regenerable rather than a screenshot nobody can edit.*

**The load-bearing line in that diagram is the single door.** Every sensor —
phone, camera, simulator — emits the identical `Observation` into
`POST /v1/observations`, and nothing downstream can tell which lane produced
it. That is what turned "build two sensing systems solo in five days" into
"build one system and three thin adapters", and it is why the cut-ladder in
PRD §3 could drop a whole lane without touching the risk engine.

The second is that **the AI layer touches the intervention engine with a
double arrow labelled "proposals only"**. Nothing in `ai/` can act. A
state-changing tool returns a proposal object carrying the literal HTTP request
an Approve button would send; a human sends it. That is enforced in
`ai/tools.py` and asserted by tests, not by convention.

---

## 3. The 2-second tick

The diagram above is the static shape. This is what actually happens on every
tick, in `app/pipeline.py`:

```mermaid
sequenceDiagram
    autonumber
    participant S as Sensing lanes
    participant P as pipeline.py
    participant G as privacy.py
    participant F as fusion.py
    participant R as risk.py
    participant A as alerting.py
    participant L as ledger.py
    participant W as WS /v1/stream

    S->>P: Observations arrive continuously and buffer
    loop every 2 s of simulated time
        P->>G: raw mesh reports
        G-->>P: k-anon suppressed, DP-noised, or dropped
        P->>F: observations for this tick
        F-->>P: ZoneState per zone + confidence + modalities_agree
        P->>R: fused state + history ring buffer
        R-->>P: ρ̇, P, ∇·v, CRS + factor decomposition, TTC
        P->>A: scored zones
        A-->>P: alert opened / updated / closed
        A->>L: alert events, hash-chained
        P->>W: tick + any alert / recommendation events
    end
    Note over P,W: measured: mean 2.9 ms, p95 11.3 ms, max 74 ms for 14 zones
```

An alert opening also triggers a counterfactual sweep for that zone, so the
recommendation panel is populated at the moment the operator looks at it rather
than when they ask.

---

## 4. Modules

The PRD's §3.3 sketch put `vision/` and `sim/` beside `api/`. They ended up
*inside* it, as `app/vision/` and `app/sim/`, because both import the twin and
the schemas and a package boundary between them would have bought nothing but
a `sys.path` problem. The vision worker is still a **separate process** — the
thing that mattered — started independently and talking to the API over HTTP.

### `apps/api/app/` — CrowdShield Core

| Module | Responsibility |
|---|---|
| `main.py` | FastAPI app, all 37 routes, the WebSocket hub, the tick loop, `/v1/sim/control` |
| `schemas.py` | Every Pydantic contract. **The source of truth** — both frontends mirror it by hand |
| `config.py` | Loads `config.yaml`. Every calibration constant in the system lives there, not in code |
| `privacy.py` | k-anonymity gate, Laplace DP, ephemeral-id rotation, coordinate rejection |
| `mesh.py` | Lane A adapter: pools raw phone reports, aggregates to Observations on the tick |
| `fusion.py` | Per-zone weighted fusion, staleness decay, `zone_confidence`, `modalities_agree` |
| `risk.py` | The state vector, pressure, CRS with per-factor contributions, both TTC estimators |
| `alerting.py` | Persistence, corroboration, hysteresis, alert lifecycle |
| `twin.py` | The venue graph, capacities, gate/edge state, local-metre projection |
| `interventions.py` | Candidate enumeration, counterfactual runner, ranking, approval fan-out |
| `routing.py` | Risk-weighted A*, and the shortest path alongside it for comparison |
| `incidents.py` | Citizen/marshal reports, clustering, corroboration → a `manual` observation |
| `marshals.py` | Roster and the upstream-pressure zone brief |
| `tasks.py` | Task dispatch and forward-only status transitions |
| `alerting.py` / `ledger.py` | Hash-chained audit log and its verifier |
| `store.py` | Ring-buffer hot state and history |
| `pipeline.py` | The tick: privacy → fusion → risk → alerting → broadcast |
| `sim/` | `engine.py` (CTM), `loader.py` (scenario YAML), `propagate.py` (forward-sim), `mesh_swarm.py` |
| `vision/` | `worker.py` (separate process), `detect.py`, `flow.py`, `homography.py`, `synthetic.py` |
| `ai/` | `client.py` (provider seam), `anthropic_provider.py`, `openrouter_provider.py`, `copilot.py`, `tools.py`, `broadcast.py`, `reports.py`, `brief.py` |

### `apps/dashboard/src/` — CrowdShield Command

Vite + React + TypeScript + Tailwind + MapLibre GL JS. One WebSocket hook feeds
every view; seven views (Live, Analytics, Incidents, Reports, Audit, Privacy,
plus the zone drill-down).

### `apps/mobile/` — CrowdShield Companion

Expo SDK 57 + expo-router. `lib/app-state.tsx` is the single source of what the
phone knows — one poll, one cache, one answer. `lib/db.ts` is the SQLite cache
and offline report queue. `components/venue-map.tsx` draws the venue from the
twin's own geometry with **no map library and nothing to fetch**, which is what
makes the airplane-mode requirement a property of the code.

---

## 5. Third-party APIs

Named explicitly because the deliverable asks for them.

| API | Used for | Where | Required? |
|---|---|---|---|
| **Anthropic Messages API** (`claude-opus-5`) | Copilot tool-use loop, multilingual broadcast structured output, incident normalisation, after-action report | `app/ai/anthropic_provider.py` | No — without a key the system runs fully and `/v1/ai/status` says what is missing |
| **OpenRouter** (OpenAI-compatible) | The same four call sites against a free model | `app/ai/openrouter_provider.py` | No — alternative to the above, selected by `AI_PROVIDER` |
| **Web Speech API** | Push-to-talk into the copilot, spoken answers out | `apps/dashboard` | No — browser-native, no key, no network egress |
| **MapLibre GL JS** | Portal basemap and layers | `apps/dashboard` | No token required |
| **Ultralytics YOLO11n** | Lane B person count | `app/vision/detect.py` | Weights load locally; no service call |
| **expo-notifications** | Zone-scoped multilingual alerts | `apps/mobile/lib/notify.ts` | **Local notifications only** — no push server, no token registry, nothing leaves the device |

There is no third-party API in the safety path. If every one of them is
unreachable, the twin still runs, risk is still scored, alerts still fire,
interventions are still ranked and routes are still computed.

---

## 6. Contracts

Three objects carry the system. All three are in `app/schemas.py`, all three
are `extra="forbid"`.

**`Observation`** — the universal sensing contract. Has no field a coordinate,
a device id, a face or an image could live in. That is the privacy guarantee:
not a policy, an absence.

**`ZoneState`** — one zone at one instant: the physical state vector, pressure,
CRS with its `drivers` decomposition summing to 1.0, TTC, `confidence`,
`modalities_agree`, and `sources`.

**`Alert`** — an open finding, raised either by what a zone *is*
(`basis="observed"`) or by what the twin says it will *become*
(`basis="forecast"`). The forecast path is where the lead time comes from.

### WebSocket event types on `/v1/stream`

`tick` · `alert` · `incident` · `action` · `recommendation` · `broadcast` ·
`task` · `sim` — one connection carries all of them.

---

## 7. Storage and deployment

Hot state is an in-process ring buffer; the twin is a JSON file loaded into
NetworkX at boot; the ledger is append-only in memory with a hash chain over
it. There is no database server to run, which is deliberate for a five-day
build — and the swap to Postgres/TimescaleDB is a connection string plus
`store.py`, which is documented in `TECH_CHOICES.md` rather than half-done.

The phone caches the twin, the last zone states, the last alerts and the last
scored route per origin zone in SQLite, so the Companion renders with no
network at all.

Run locally: one Python process for the API, one Vite dev server, one Expo dev
server, and optionally one vision worker process. See the root `README.md`.

---

## 8. Where this differs from the PRD sketch

Stated because the PRD is the contract and silent drift from it is not a
virtue.

| PRD §3.3 said | What was built | Why |
|---|---|---|
| `apps/vision/`, `apps/sim/` as siblings of `apps/api/` | `apps/api/app/vision/`, `apps/api/app/sim/` | Both import the twin and the schemas. The vision worker is still a separate process, which was the actual requirement |
| Mobile uses `react-native-maps` | The venue is drawn from the twin's own geometry, no map library | On Android that package is the Google Maps SDK: a billed API key, a native rebuild and a live tile server to draw fourteen rectangles the app already had. PRD §17 R7 named this fallback ("SVG venue map instead of a map SDK") before Day 1 |
| SQLModel + SQLite for server state | In-process ring buffer | Nothing in the demo outlives the process, and a schema migration was five days of risk for zero demo value |
| Expo push notifications | Local notifications, raised on-device | The server never learns who to notify because it never learns where anyone is. A remote push would need a token registry — which is a deployment task, not a design one; `notifyZoneAlerts` keeps its signature |
| `claude-opus-5` only | A provider seam with Anthropic **and** OpenRouter | Built to run without Anthropic credentials. See `docs/AI_LAYER.md` §2 |

---

## 9. Further reading

| Document | What it covers |
|---|---|
| [`PRD.md`](PRD.md) | The build contract. Authoritative on intent |
| [`RISK_MODEL.md`](RISK_MODEL.md) | How risk is scored, calibrated, and what it measures |
| [`INTERVENTIONS.md`](INTERVENTIONS.md) | The counterfactual engine, its ranking function, what approval does |
| [`AI_LAYER.md`](AI_LAYER.md) | The copilot, its tools, the provider seam, and what is verified live |
| [`COMPANION.md`](COMPANION.md) | The mobile app, the privacy boundary, degraded mode |
| [`TECH_CHOICES.md`](TECH_CHOICES.md) | Every stack decision and what it cost |
| [`PRIVACY_AND_COMPLIANCE.md`](PRIVACY_AND_COMPLIANCE.md) | Controls matrix, DPDP mapping, and the evidence for each claim |
| [`API.md`](API.md) | The HTTP and WebSocket surface |
| [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) | The video, shot by shot, with the commands that drive each shot |
