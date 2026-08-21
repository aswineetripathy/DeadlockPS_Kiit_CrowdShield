# CrowdShield — Privacy & compliance

> Deliverable 8.3, and the "compliance checks" the deliverables list names
> explicitly. PRD §12 as a standalone, checkable document.
>
> **Every claim below is either a line of code you can open or a command you
> can run.** Where the PRD promised something the build did not deliver, §7
> says so.

---

## 1. The claim

A crowd-safety system that reads as surveillance is a system that never gets
deployed. So the design target was not "we handle personal data carefully" but
something stronger and checkable:

> **CrowdShield cannot identify anyone, because identity is never represented.**

Not disabled. Not access-controlled. **Not present in the schema.** There is no
code path that could leak a face, a name, a phone number, a device id or a
coordinate, because none of those is a field anywhere an outside party can
write to.

The one deliberate exception is a marshal on shift, and §4 states it plainly.

---

## 2. Six design principles

1. **Anonymity by construction, not by promise.** The inbound schema has no
   field capable of identifying a person.
2. **Aggregate-only.** The system counts and forecasts. It never tracks,
   recognises, or re-identifies.
3. **Edge-first.** Location → zone resolution happens on the phone. Frame →
   number conversion happens at the camera. Raw data does not traverse the
   network.
4. **No biometrics, ever.** No face detection, no gait analysis, no person
   re-identification. Not switched off — **not in the codebase**. See §3.4.
5. **Human-in-the-loop.** No autonomous action. Every recommendation requires
   an approval, including every AI-generated one.
6. **Auditable.** A hash-chained ledger of every automated recommendation and
   every human decision.

---

## 3. Controls matrix — with evidence you can run

### 3.1 Individual tracking via location

**Control.** The phone resolves its own zone with an on-device point-in-polygon
test (`apps/mobile/lib/geo.ts`) and transmits only a zone id. No coordinate
appears in any inbound schema, and every inbound model is `extra="forbid"`, so
a payload that carries one is rejected rather than ignored.

**Evidence — the full inbound surface:**

| Schema | Fields | `extra` |
|---|---|---|
| `Observation` | `obs_id, zone_id, source_id, modality, ts, count, density, velocity, speed_var, divergence, motion_mix, counterflow, throughflow, coverage, confidence, ephemeral_id` | `forbid` |
| `MeshReport` | `zone_id, motion_state, speed_bucket, ephemeral_id, ts` | `forbid` |
| `IncidentCreate` | `zone_id, category, reported_by_role, raw_text, lang` | `forbid` |
| `MarshalCheckIn` | `zone_id, name` | `forbid` |

`velocity` is a **zone-mean floor-plane vector**, not a person's path.

**Check it yourself**, against a running server:

```sh
curl -s -o /dev/null -w '%{http_code}\n' -X POST localhost:8000/v1/mesh/reports \
  -H 'content-type: application/json' \
  -d '{"reports":[{"zone_id":"Z05","motion_state":"still","speed_bucket":"slow",
       "ephemeral_id":"aabbccddeeff","ts":"2026-08-21T09:00:00Z","lat":20.29,"lon":85.84}]}'
# 422 — the coordinate is refused, not silently dropped
```

Verified: **422**. The same payload shape against
`/v1/marshals/{id}/presence` also returns **422**.

### 3.2 Re-identification via a device identifier

**Control.** `ephemeral_id` is a random value generated on the device and
rotated every 15 minutes. It exists for one purpose: de-duplicating a phone
that reports twice inside one aggregation window, so that one report equals one
person for the k-anonymity count. It is never persisted and never joined across
windows.

**Evidence.** `apps/api/app/privacy.py::dedupe`, `apps/mobile/lib/mesh.ts`.
Rotation interval: `config.yaml → privacy.id_rotation_minutes` = **15**.

### 3.3 Inference from small-population zones

**Control.** k-anonymity suppression: a zone's mesh figure is published only
if at least **k = 5** distinct reporters are behind it. Below that the zone
publishes nothing rather than publishing a small number.

**Evidence.** `privacy.py::kanon_gate`, called after `dedupe` (order matters —
dedupe is what makes one report equal one person). Live, from a running
system:

```sh
curl -s localhost:8000/v1/privacy/status
```

```json
{ "k_anonymity": 5, "dp_epsilon": 1.0,
  "reporting_zones": ["Z04","Z05","Z06","Z07","Z08"],
  "suppressed_zones": ["Z01","Z03","Z11", "..."],
  "distinct_reporters": 3172 }
```

Suppression is **visible in the portal's Privacy view** as it happens, which is
the difference between a policy and a control.

### 3.4 Facial identification from CCTV

**Control.** The vision worker runs at the edge as a separate process. Frames
are processed in memory and discarded; only numeric observations leave. The
only model loaded is **YOLO11n**, a person *detector* — it emits bounding-box
counts and has no identity output.

**Evidence — there is no biometric code to disable.** A grep of the entire
server for `face|facenet|arcface|insightface|gait|reid|re-identif|deepsort`
returns exactly two hits, and neither is biometrics:

- `app/vision/flow.py:5` — a comment explaining why multi-object **tracking was
  rejected**: *"Multi-object tracking in dense crowds is fragile, slow, and —
  critically — re-identifies individuals, which PRD §12.1 promises never to
  do."* Farnebäck dense optical flow gives the same three quantities the risk
  model needs with no identity at all.
- `app/sim/engine.py:69` — `GAIT_DISPERSION`, a walking-speed variance constant
  in the crowd *simulator*. It is a number, not an analysis of anybody's walk.

The single model file in the repository is `yolo11n.pt`. There is no face
embedding model, no re-ID model, and no tracker.

### 3.5 Membership inference from published counts

**Control.** Laplace differential privacy on published mesh counts, ε = 1.0,
sensitivity Δf = 1, giving σ ≈ 1.41 persons.

**Evidence.** `privacy.py::dp_noise` — `n' = n + Lap(scale = 1/ε)`.
`config.yaml → privacy.dp_epsilon` = **1.0**.

**Stated honestly:** ε = 1.0 per published figure is a *per-release* guarantee,
not a composed budget over a whole event. A production deployment publishing
every 2 s for eight hours needs a composition analysis and an ε ledger. That is
named in §7 rather than implied away.

### 3.6 Indefinite retention

**Control.** Retention tiers are configured: raw 24 h, anonymised series 30 d,
ledger 1 y (`config.yaml → privacy.retention`), and `privacy.py::purge_stale`
is the mechanism.

**Stated honestly:** in this build a raw mesh report's real lifetime is *far
shorter* than the 24 h ceiling — it is aggregated and discarded within one
`mesh.aggregation_window_seconds` window, well under a minute — and because
nothing is persisted to disk server-side (see `TECH_CHOICES.md` §2), there is
no scheduled purge job, because there is no store to purge. `purge_stale` is
real and tested so that the *mechanism* is not aspirational: a persistent store,
were one added, would call it and inherit correct behaviour rather than needing
one written. **The PRD's §12.2 evidence cell `store.py::purge` does not
exist.** See §7.

### 3.7 Automated decisions without recourse

**Control.** Nothing in the system acts on its own.

- Every intervention requires an explicit human approval
  (`POST /v1/interventions/apply`).
- Every recommendation is shown with its **full factor decomposition**, so an
  operator sees *why* — the CRS drivers sum to 1.0 and are rendered as a
  stacked bar, not a black-box score.
- **The AI layer cannot act at all.** A state-changing copilot tool returns a
  *proposal* object carrying the literal HTTP request an Approve button would
  send. A human sends it. This is enforced in `app/ai/tools.py` and asserted by
  tests, including one that checks `GET /v1/tasks` is byte-identical either
  side of a copilot turn that "dispatched" marshals.

### 3.8 Tamper-evidence

**Control.** Append-only ledger with a SHA-256 hash chain over every automated
recommendation and human decision.

**Evidence.**

```sh
curl -s localhost:8000/v1/audit/verify   # {"intact":true,"entries":N}
```

Verified live: `{"intact": true}`. The portal's Audit view shows the chain and
the verify badge.

### 3.9 Function creep — safety data repurposed for policing

**Control.** Purpose limitation is stated in the consent screen, and enforced
by the schema: **there is no identity data to repurpose.** A subpoena for "who
was in Zone 5" cannot be answered by this system, because the answer was never
recorded.

---

## 4. The one identified record in the system

**A marshal is not anonymous, and the code says so at the top of
`app/marshals.py`.** `MarshalCheckIn` carries a `name`.

This is deliberate and it is the honest design. A marshal is a member of staff
on shift; PRD §10.2's Roster exists so that coverage gaps are *visible* — "no
marshal in this hot zone" — which is impossible to do anonymously. The
mitigations are real:

- Presence is **zone-level**. `MarshalCheckIn` has no coordinate field either,
  and a payload carrying one returns 422 (verified above).
- It is **ephemeral**: a marshal who stops reporting for five minutes drops off
  the roster rather than greying out.
- It is **shift-scoped**: cleared by a scenario reset.
- It is **staff data under an employment relationship**, not public data
  collected from attendees.

`test_presence_has_no_field_a_coordinate_could_live_in` pins that boundary in
the schema rather than in a convention.

Any privacy document that claimed blanket anonymity while this field existed
would be wrong, and would deserve to be caught.

---

## 5. Consent (PRD §10.4)

The first launch asks one question with **two equally weighted answers**:

| Choice | What happens |
|---|---|
| **Contribute anonymous safety data** | The phone resolves its zone and reports it. |
| **Alerts only** | The phone resolves its zone and reports **nothing**. |

"Alerts only" is a **fully functional mode, not a degraded one**. That required
splitting the sensing pipeline at the privacy boundary rather than gating the
whole of it:

```
  expo-location ─┐
  accelerometer ─┤   useDeviceZone()    runs for anyone who answered at all
                 ▼
       zone_id · motion_state · speed_bucket
  ───────────────── PRIVACY BOUNDARY ─────────────────
                 ▼   useMeshReporter()  runs only for "Contribute"
       POST /v1/mesh/reports every 12 s
```

If the phone stopped resolving its own zone, "Alerts only" would lose
zone-scoped alerts, the "you are in" card and the route out — which would make
it the punishment option and the consent screen a dark pattern with extra
steps. The split is what makes the promise on that screen true.

The **Privacy screen** is reachable at any time and states what is collected in
plain language, in all eight languages, with a "delete everything on this
phone" control that actually clears the local database.

---

## 6. DPDP Act 2023 alignment

India's **Digital Personal Data Protection Act, 2023** governs *personal data*.
The architectural point, stated precisely:

> **CrowdShield's operational data is not personal data.** Zone-level counts
> carrying Laplace noise, suppressed below k = 5, keyed by identifiers that
> rotate every 15 minutes, are anonymised aggregates.

We nonetheless apply the Act's principles as a **design floor**, because
"we're exempt" is a bad answer to give a regulator and a worse one to give a
crowd.

| DPDP principle | Implementation | Where |
|---|---|---|
| Notice & consent | Plain-language first-launch screen; equally weighted "Alerts only" | `apps/mobile/app/consent.tsx` |
| Purpose limitation | Real-time crowd safety only; stated in the notice, enforced by the schema | `app/schemas.py` |
| Data minimisation | Zone id + motion class. No name, phone, email, device id or coordinate | §3.1 |
| Storage limitation | 24 h / 30 d / 1 y tiers; mechanism in `purge_stale` — see §3.6 for what is and is not enforced | `config.yaml`, `app/privacy.py` |
| Withdrawal of consent | One control; sensing stops immediately; alerts continue | `apps/mobile/app/privacy.tsx` |
| Security safeguards | TLS in transit; **no personal data at rest to breach** | — |
| Grievance redressal | Contact route on the app's Privacy screen | `apps/mobile/app/privacy.tsx` |

---

## 7. Where this build falls short of the PRD's privacy claims

Listed because a compliance document that only lists successes is not a
compliance document.

| PRD §12 claimed | Reality | Consequence |
|---|---|---|
| "automated purge job", evidence `store.py::purge` | **No such function.** Nothing is persisted server-side, so there is nothing to purge; `privacy.py::purge_stale` is the mechanism and is exercised at the aggregation-window boundary | The retention *policy* is configured and the *mechanism* is tested, but no scheduled job runs. A deployment that adds persistence must add the job |
| DP ε = 1.0 | True per published figure, but there is **no composition accounting** across the thousands of figures an 8-hour event publishes | The stated guarantee is per-release. A production deployment needs an ε budget ledger |
| "TLS in transit" | The demo runs over plain HTTP on a LAN | Correct for a deployment, not demonstrated here |
| No auth | Out of scope by PRD §2.3 — the demo has no login | An operator console with no authentication is a deployment blocker, and is named as one |

---

## 8. The compliance checklist

Run these against a live server. Every one is a single command.

| # | Check | Command | Expected |
|---|---|---|---|
| 1 | A coordinate is rejected, not ignored | `curl` in §3.1 | `422` |
| 2 | k-anonymity is active and visible | `curl -s localhost:8000/v1/privacy/status` | `k_anonymity: 5`, non-empty `suppressed_zones` |
| 3 | DP epsilon is what is documented | same | `dp_epsilon: 1.0` |
| 4 | The audit chain is intact | `curl -s localhost:8000/v1/audit/verify` | `{"intact": true}` |
| 5 | No biometric model is present | `grep -rniE 'face\|gait\|reid\|deepsort' apps/api/app --include=*.py` | two hits, both comments — see §3.4 |
| 6 | No secret is committed | `git log --all -p \| grep -E 'sk-ant-\|sk-or-v1-'` | no output |
| 7 | The AI layer cannot act | `pytest tests/test_ai_layer.py -k proposal` | passes |
| 8 | The privacy gate is tested | `pytest tests/test_privacy.py` | passes |

Items 1–4 were run against a live server while writing this document and
produced exactly the expected results.

---

## 9. Further reading

- [`ARCHITECTURE.md`](ARCHITECTURE.md) — where the privacy gate sits in the
  dataflow, and why it is before fusion rather than after
- [`COMPANION.md`](COMPANION.md) §2 — the privacy boundary on the device, and
  where it moved
- [`AI_LAYER.md`](AI_LAYER.md) §5 — the proposal gate, and the tests that hold it
- [`RISK_MODEL.md`](RISK_MODEL.md) — what is computed from the anonymised
  aggregates, and why it needs nothing finer
