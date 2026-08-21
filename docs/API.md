# CrowdShield — API reference

> **Generated** by `apps/api/scripts/gen_api_docs.py` from the FastAPI
> app's own OpenAPI schema. Do not edit by hand — run the script.
> A live server also serves the interactive version at `/docs`, and the
> raw schema at `/openapi.json`.

39 endpoints across 37 paths, plus one WebSocket (§3).

Base URL in development: `http://localhost:8000`. There is no
authentication — PRD §2.3 puts auth and RBAC explicitly out of scope for
the demo, and `docs/PRIVACY_AND_COMPLIANCE.md` §7 names that as a
deployment blocker rather than pretending otherwise.

---

## 1. Contents

- [Health](#health)
- [Twin & state](#twin--state)
- [Ingest](#ingest)
- [Privacy](#privacy)
- [Alerts](#alerts)
- [Incidents](#incidents)
- [Interventions](#interventions)
- [Routing](#routing)
- [Marshals & tasks](#marshals--tasks)
- [AI layer](#ai-layer)
- [Reports](#reports)
- [Audit](#audit)
- [Simulator](#simulator)
- [WebSocket `/v1/stream`](#3-websocket-v1stream)
- [Core models](#4-core-models)

---

## 2. Endpoints

### Health

*Is the server up, and which venue is loaded.*

#### `GET /healthz`

Healthz

**Responses:** `200`

### Twin & state

*The venue graph and its live per-zone state. Everything else is derived from these.*

#### `GET /v1/state`

Get State

**Responses:** `200` → `ZoneState[]`

#### `GET /v1/twin`

Get Twin

**Responses:** `200` → `TwinVenue`

#### `GET /v1/zones/{zone_id}`

Get Zone

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `zone_id` | path | yes | string | — |

**Responses:** `200` → `ZoneState` · `422` → `HTTPValidationError`

#### `GET /v1/zones/{zone_id}/forecast`

The twin-propagation trajectory behind the zone drill-down's actual-vs-predicted chart (PRD §9.1 task 4.4, §6.5 estimator 2).

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `zone_id` | path | yes | string | — |

**Responses:** `200` → `ZoneForecastOut` · `422` → `HTTPValidationError`

#### `GET /v1/zones/{zone_id}/history`

Scored time-series for charts (PRD §11.1).

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `zone_id` | path | yes | string | — |
| `window` | query | no | string | `30m` |

**Responses:** `200` → `ZoneState[]` · `422` → `HTTPValidationError`

### Ingest

*The single door every sensing lane comes through, plus Lane A's pre-aggregation door.*

#### `POST /v1/mesh/reports`

Lane A's real door (PRD §5.2): raw per-phone reports, pre-aggregation and pre-privacy-gate.

**Body:** [`MeshReportBatch`](#4-core-models)

**Responses:** `200` · `422` → `HTTPValidationError`

#### `POST /v1/observations`

The one ingest door every already-anonymised sensing lane uses (PRD §5.1) — a real vision worker (`apps/api/app/vision/worker.py`, run as its own edge process per PRD §5.3) posts here directly.

**Body:** [`ObservationBatch`](#4-core-models)

**Responses:** `200` · `422` → `HTTPValidationError`

### Privacy

*Live evidence of what the privacy gate is doing this moment.*

#### `GET /v1/privacy/status`

PRD §11.3: live evidence of what the privacy gate is doing this moment — which zones are currently mesh-suppressed below k, which are publishing, and the k/epsilon it is enforcing.

**Responses:** `200`

### Alerts

*Corroboration-gated findings, and their lifecycle.*

#### `GET /v1/alerts`

Open alerts with their TTC and factor decomposition.

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `active` | query | no | boolean | `True` |

**Responses:** `200` → `Alert[]` · `422` → `HTTPValidationError`

#### `PATCH /v1/alerts/{alert_id}`

Acknowledge an alert.

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `alert_id` | path | yes | string | — |

**Body:** [`AlertPatch`](#4-core-models)

**Responses:** `200` → `Alert` · `422` → `HTTPValidationError`

### Incidents

*Citizen and marshal reports, clustered and normalised.*

#### `GET /v1/incidents`

Get Incidents

**Responses:** `200` → `Incident[]`

#### `POST /v1/incidents`

File a report (PRD §10.1) and fold it into an incident (PRD §8.3).

**Body:** [`IncidentCreate`](#4-core-models)

**Responses:** `200` → `Incident` · `422` → `HTTPValidationError`

#### `PATCH /v1/incidents/{incident_id}`

Patch Incident

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `incident_id` | path | yes | string | — |

**Body:** [`IncidentPatch`](#4-core-models)

**Responses:** `200` → `Incident` · `422` → `HTTPValidationError`

### Interventions

*The counterfactual engine: what could be done, what each option would do, and doing it.*

#### `GET /v1/interventions`

List Interventions

**Responses:** `200` → `AppliedIntervention[]`

#### `POST /v1/interventions/apply`

Execute an approved action set (PRD §7.4).

**Body:** [`ApplyRequest`](#4-core-models)

**Responses:** `200` → `AppliedIntervention` · `422` → `HTTPValidationError`

#### `GET /v1/interventions/recommend`

Ranked counterfactuals for a zone (PRD §7.2).

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `zone` | query | yes | string | — |

**Responses:** `200` → `RecommendationSet` · `422` → `HTTPValidationError`

#### `POST /v1/interventions/simulate`

The counterfactual for an arbitrary action set — the primitive `/recommend` sweeps with, exposed on its own so an operator can ask about something the engine did not think to enumerate (PRD §11.2).

**Body:** [`SimulateRequest`](#4-core-models)

**Responses:** `200` → `InterventionOutcome` · `422` → `HTTPValidationError`

#### `GET /v1/interventions/{intervention_id}`

One executed intervention, including the observed curve accumulated since — PRD §7.4's predicted-versus-actual overlay.

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `intervention_id` | path | yes | string | — |

**Responses:** `200` → `AppliedIntervention` · `422` → `HTTPValidationError`

### Routing

*Risk-weighted paths out, with the shortest path alongside for comparison.*

#### `GET /v1/routes/safe`

`to` is a zone id, or `EXIT` for the nearest safe way out.

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `from` | query | yes | string | — |
| `to` | query | no | string | `EXIT` |

**Responses:** `200` → `SafeRoute` · `422` → `HTTPValidationError`

### Marshals & tasks

*The roster, the zone brief, and task dispatch.*

#### `GET /v1/marshals`

The roster: who is on duty, roughly where, and how much they are carrying (PRD §10.2).

**Responses:** `200` → `Marshal[]`

#### `POST /v1/marshals/{marshal_id}/presence`

A marshal's phone reporting in.

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `marshal_id` | path | yes | string | — |

**Body:** [`MarshalCheckIn`](#4-core-models)

**Responses:** `200` → `Marshal` · `422` → `HTTPValidationError`

#### `POST /v1/marshals/{marshal_id}/tasks`

Dispatch Task

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `marshal_id` | path | yes | string | — |

**Body:** [`TaskCreate`](#4-core-models)

**Responses:** `200` → `Task` · `422` → `HTTPValidationError`

#### `GET /v1/tasks`

List Tasks

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `marshal` | query | no | — | — |
| `zone` | query | no | — | — |

**Responses:** `200` → `Task[]` · `422` → `HTTPValidationError`

#### `POST /v1/tasks`

Dispatch into a zone's queue, unassigned (PRD §11.2's task model with the roster deferred to Phase 7 — see app/tasks.py).

**Body:** [`TaskCreate`](#4-core-models)

**Responses:** `200` → `Task` · `422` → `HTTPValidationError`

#### `PATCH /v1/tasks/{task_id}`

Marshal status transition.

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `task_id` | path | yes | string | — |

**Body:** [`TaskPatch`](#4-core-models)

**Responses:** `200` → `Task` · `422` → `HTTPValidationError`

#### `GET /v1/zones/{zone_id}/brief`

PRD §10.2's Zone Brief — the zone's live state and what is heading toward it.

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `zone_id` | path | yes | string | — |

**Responses:** `200` → `ZoneBrief` · `422` → `HTTPValidationError`

### AI layer

*Copilot, multilingual broadcast, and the status endpoint that says what is configured.*

#### `GET /v1/ai/status`

Whether the AI layer is configured, and what still works without it — so the portal can say so plainly instead of making an operator infer it from a failed request.

**Responses:** `200` → `AIStatus`

#### `POST /v1/broadcast`

Send an approved announcement (PRD §11.3).

**Body:** [`BroadcastSendRequest`](#4-core-models)

**Responses:** `200` → `Broadcast` · `422` → `HTTPValidationError`

#### `POST /v1/broadcast/draft`

Generate a multilingual announcement.

**Body:** [`BroadcastDraftRequest`](#4-core-models)

**Responses:** `200` → `BroadcastDraft` · `422` → `HTTPValidationError`

#### `GET /v1/broadcasts`

List Broadcasts

**Responses:** `200` → `Broadcast[]`

#### `POST /v1/copilot/message`

One copilot turn, streamed as Server-Sent Events (PRD §11.3).

**Body:** [`CopilotMessage`](#4-core-models)

**Responses:** `200` · `422` → `HTTPValidationError`

#### `GET /v1/copilot/proposals`

List Proposals

**Responses:** `200` → `CopilotProposal[]`

### Reports

*Incident summaries and after-action reports.*

#### `GET /v1/reports`

List Reports

**Responses:** `200` → `AfterActionReport[]`

#### `GET /v1/reports/after-action/{incident_id}`

Generate an after-action report, streamed as plain text (PRD §8.4).

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `incident_id` | path | yes | string | — |

**Responses:** `200` · `422` → `HTTPValidationError`

### Audit

*The hash-chained ledger and its verifier.*

#### `GET /v1/audit`

PRD §11.3's `GET /v1/audit?from=&to=`.

| Parameter | In | Required | Type | Default |
|---|---|---|---|---|
| `from` | query | no | — | — |
| `to` | query | no | — | — |

**Responses:** `200` → `AuditEntry[]` · `422` → `HTTPValidationError`

#### `GET /v1/audit/verify`

Verify Audit

**Responses:** `200`

### Simulator

*Playback control over the scripted scenario — the demo's transport bar.*

#### `POST /v1/sim/control`

Sim Control

**Body:** [`SimControlRequest`](#4-core-models)

**Responses:** `200` → `SimMessage` · `422` → `HTTPValidationError`

#### `GET /v1/sim/status`

Sim Status

**Responses:** `200` → `SimMessage`

---

## 3. WebSocket `/v1/stream`

One connection carries everything. FastAPI does not describe WebSocket
routes in OpenAPI, so this section is derived from the message models in
`app/schemas.py` instead — the `type` field is the discriminator.

| `type` | Model | Emitted when |
|---|---|---|
| `action` | `ActionMessage` | An intervention is applied |
| `alert` | `AlertMessage` | An alert opens, materially changes, or closes |
| `broadcast` | `BroadcastMessage` | A multilingual broadcast is approved and sent |
| `incident` | `IncidentMessage` | A citizen or marshal report is filed or its status changes |
| `recommendation` | `RecommendationMessage` | A counterfactual sweep finishes for a zone |
| `sim` | `SimMessage` | Playback state changes — start, pause, seek, speed, reset |
| `task` | `TaskMessage` | A marshal task is issued or transitions |
| `tick` | `TickMessage` | Every simulator tick — the full list of `ZoneState` |

---

## 4. Core models

The three that carry the system. Full definitions — every model, every
field, every constraint — are in `apps/api/app/schemas.py`, which is the
source of truth both frontends mirror by hand.

Every inbound model is `extra="forbid"`: a payload carrying a field the
schema does not define is **rejected with 422**, not silently ignored.
That is what makes the privacy claim in
`docs/PRIVACY_AND_COMPLIANCE.md` §3.1 checkable rather than aspirational.

### `Observation`

The universal sensing contract. All three lanes emit this, and nothing downstream knows which lane produced it. It has no field a coordinate, a device id, a face or an image could live in.

| Field | Type |
|---|---|
| `obs_id` | `str` |
| `zone_id` | `str` |
| `source_id` | `str` |
| `modality` | `Literal['mesh', 'vision', 'sim', 'manual']` |
| `ts` | `datetime.datetime` |
| `count` | `int | None` |
| `density` | `float | None` |
| `velocity` | `tuple[float, float] | None` |
| `speed_var` | `float | None` |
| `divergence` | `float | None` |
| `motion_mix` | `dict[str, float] | None` |
| `counterflow` | `float | None` |
| `throughflow` | `float | None` |
| `coverage` | `float` |
| `confidence` | `float` |
| `ephemeral_id` | `str | None` |

### `ZoneState`

One zone at one instant: the physical state vector, pressure, CRS with its `drivers` decomposition summing to 1.0, TTC, confidence, `modalities_agree` and `sources`.

| Field | Type |
|---|---|
| `zone_id` | `str` |
| `ts` | `datetime.datetime` |
| `density` | `float` |
| `density_roc` | `float` |
| `velocity` | `tuple[float, float]` |
| `speed_var` | `float` |
| `divergence` | `float` |
| `counterflow_ratio` | `float` |
| `jostle_fraction` | `float` |
| `throughflow` | `float` |
| `occupancy` | `int` |
| `pressure` | `float` |
| `crs` | `float` |
| `level` | `Literal['green', 'amber', 'orange', 'red', 'critical']` |
| `ttc_min` | `float | None` |
| `crs_forecast` | `float | None` |
| `drivers` | `dict[str, float]` |
| `confidence` | `float` |
| `modalities_agree` | `bool` |
| `sources` | `list[str]` |

### `Alert`

An open finding, raised either by what a zone *is* (`basis="observed"`) or by what the twin says it will *become* (`basis="forecast"`). The forecast path is where the lead time comes from.

| Field | Type |
|---|---|
| `id` | `str` |
| `zone_id` | `str` |
| `level` | `Literal['green', 'amber', 'orange', 'red', 'critical']` |
| `crs` | `float` |
| `crs_observed` | `float` |
| `crs_forecast` | `float | None` |
| `basis` | `Literal['observed', 'forecast']` |
| `ttc_min` | `float | None` |
| `drivers` | `dict[str, float]` |
| `confidence` | `float` |
| `corroborated_by` | `list[str]` |
| `opened_at` | `datetime.datetime` |
| `opened_at_sim_min` | `float | None` |
| `updated_at` | `datetime.datetime` |
| `closed_at` | `datetime.datetime | None` |
| `state` | `Literal['open', 'acknowledged', 'closed']` |

---

*Regenerate with `python apps/api/scripts/gen_api_docs.py`.*
