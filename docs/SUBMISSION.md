# CrowdShield — Submission package & final checklist

> Phase 8, tasks 8.4 and 8.7. PRD §19's Definition of Done, marked against what
> is actually true — including the rows that are not ticked.

Every ✅ below was verified by running something. Every ⬜ is genuinely
outstanding. Nothing is marked done because it is nearly done.

---

## 1. Mandatory deliverables

| # | Deliverable | State | Where |
|---|---|---|---|
| 1 | **Working mobile app** — visitor + marshal, on a real device | ✅ | `apps/mobile`. Real-device Test A run 2026-08-21: launch, navigation, zone resolution, Home and the venue map all pass |
| 2 | **Working reporting portal** — live command view **and** reports/analytics | ✅ | `apps/dashboard`, seven views. PRD §2.1 A3 builds both readings of "reporting portal" |
| 3 | **Architecture diagram** — data flow, modules, third-party APIs | ✅ | [`ARCHITECTURE.md`](ARCHITECTURE.md) §2, Mermaid source + [`assets/architecture.png`](assets/architecture.png) |
| 4 | **Source code** — clean clone runs, no secrets | ✅ | Verified in §3 below |
| 5 | **Pitch deck**, ≤ 10 slides | ✅ | [`deck/index.html`](deck/index.html) — 10 slides, exports to a 10-page 16:9 PDF |
| 6 | **Demo video** | ⬜ | **Not recorded.** [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md) is the shot-by-shot script with the command that drives each beat and the real number that will be on screen |
| 7 | **Documentation** — tech choices, assumptions, compliance checks | ✅ | [`TECH_CHOICES.md`](TECH_CHOICES.md), [`PRIVACY_AND_COMPLIANCE.md`](PRIVACY_AND_COMPLIANCE.md), [`API.md`](API.md), [`ARCHITECTURE.md`](ARCHITECTURE.md) |

**One deliverable outstanding: the video.** It needs a screen recorder and a
voice, and neither is something the repository can produce. Everything it
depends on is built, running, and scripted.

---

## 2. Functional checklist (PRD §19)

| Item | State | Evidence |
|---|---|---|
| Digital twin loads and renders on both surfaces | ✅ | `GET /v1/twin` → 14 zones, 15 edges, 10 gates; portal map and phone plan both draw it |
| All three sensing lanes emit through `/v1/observations` | ✅ | `tests/test_pipeline.py`, and a live run shows Z05 sourced by `cam-east-corridor` + `mesh` + `sim` |
| Fusion produces per-zone confidence and modality agreement | ✅ | `ZoneState.confidence`, `.modalities_agree`, `.sources` |
| Risk engine computes ρ, P, ∇·v, κ, CRS, TTC with factor decomposition | ✅ | `tests/test_risk.py`; drivers sum to 1.0 |
| Corroboration-gated alert with ≥ 5 min lead time | ✅ | **8.6 min** measured — alert t=21.2 vs. observed Red t=29.8 |
| Counterfactual engine returns ≥ 3 ranked interventions with deltas | ✅ | **23 candidates in 306 ms**, top 3 ranked with Δpressure / ΔTTC / Δexposed |
| Approving an intervention reconfigures the twin and reduces forecast risk | ✅ | `replay.py --intervene Z05@21.5`: predicted 75.9 → 1.8, observed 3.2 |
| Safe route returns a risk-weighted path differing from the shortest | ✅ | `/v1/routes/safe` returns both, plus `differs` and the reason |
| Incident report submits from the app and appears in the portal | ✅ | `POST /v1/incidents` live; queues offline and flushes on the next good poll |
| Marshal task dispatch reaches a real phone | ✅ | `/v1/tasks`, `/v1/marshals/{id}/tasks`; Tasks tab on the device |
| Copilot answers using live state via tool calls | ✅ | Live against OpenRouter: `get_zone_state(Z05)` returned the backend's numbers to the digit and the answer quoted them — `AI_LAYER.md` §9 |
| Multilingual alerts reach a real phone in ≥ 3 languages | ✅ | The app's own eight languages are compiler-enforced; a zone alert is raised in the phone's language |
| **AI-generated** multilingual broadcast | ⚠️ | Needs an **Anthropic** key. On a free OpenRouter model the endpoint answers `503` naming the reason — `AI_LAYER.md` §3 has the measured capability matrix |
| Voice question → spoken answer | ⚠️ | Web Speech API, Chrome-family only. Wired and reviewable; not exercised in this environment |

---

## 3. Source-code hygiene (task 8.4)

**Clean clone verified on 2026-08-21**, by exporting the tracked tree to an
empty directory and following the README exactly — no reuse of any existing
virtualenv or `node_modules`.

| Check | Result |
|---|---|
| Tracked files exported | 189 |
| No `.venv`, `node_modules` or `.env` in the tree | ✅ |
| `python -m venv .venv && pip install -r requirements-dev.txt` | ✅ clean |
| `pytest` in the fresh venv | ✅ **462 passed, 1 skipped** |
| Server starts and serves the twin | ✅ `{"ok":true,"venue":"mela-ground"}`, 14 zones |
| No credentials → API still runs, `/v1/ai/status` names the missing variable | ✅ |
| `npm ci && npm run build` (dashboard) | ✅ 122 packages, builds clean |
| `npm ci && npx tsc --noEmit` (mobile) | ✅ clean |
| Secrets anywhere in git **history** | ✅ none — `git log --all -p \| grep -E 'sk-ant-\|sk-or-v1-\|AIza'` is empty |
| `.env.example` present for both apps that need one | ✅ `apps/api/.env.example`, `apps/mobile/.env.example` |
| `.env` git-ignored | ✅ |

**One real defect this check caught**, now fixed: `cv2` is imported at module
level by `app/vision/` and reached from `app/main.py`, but
`opencv-python-headless` was in **no** requirements file — so a clean clone
could not start the server at all. It is now in `requirements.txt`, and the
`requirements-vision.txt` that `detect.py`'s error message already referenced
now exists (torch + ultralytics, kept separate because nothing else needs a
gigabyte of it). That is exactly what task 8.4 exists to find.

**Known and accepted:** `npm audit` reports 21 findings in the mobile tree,
all transitive through `expo` and `react-native` and reducing to two
advisories — `image-size` (high) and `uuid` (moderate). Both come from the
Expo SDK 57 pinned dependency graph, not from a package this project chose.
Forcing them would diverge from the SDK's pins, which `expo-doctor` would then
flag and which risks the build. At feature freeze the correct action is to
record it, not to `npm audit fix --force` on the last day. The dashboard
reports **0 vulnerabilities**.

---

## 4. Privacy & ethics checklist (PRD §19)

| Item | State | Evidence |
|---|---|---|
| No coordinates, device IDs or images in the server data model | ✅ | Full inbound schema listed in [`PRIVACY_AND_COMPLIANCE.md`](PRIVACY_AND_COMPLIANCE.md) §3.1; posting a coordinate returns **422** |
| k-anonymity suppression demonstrably active | ✅ | `/v1/privacy/status` lists live `suppressed_zones`; visible in the portal's Privacy view |
| DP noise applied, ε documented | ✅ | ε = 1.0, Laplace, sensitivity 1 — `privacy.py::dp_noise` |
| Consent flow with a functional "Alerts only" | ✅ | Sensing split at the privacy boundary so the mode is fully functional, not degraded |
| Audit ledger verifies intact | ✅ | `/v1/audit/verify` → `{"intact": true}` |
| `PRIVACY_AND_COMPLIANCE.md` with DPDP mapping and controls matrix | ✅ | Written, with §7 listing where the build falls short of the PRD's own claims |
| Zero biometrics | ✅ | No face, gait or re-ID model in the repository. The only model is YOLO11n, a person detector |

---

## 5. Measured numbers (PRD §19, slide 9)

All measured on this machine, on CPU, and reproducible with the commands
given.

| Metric | Target | Measured | Command |
|---|---|---|---|
| Alert lead time | 8–10 min | **8.6 min** | `python scripts/replay.py` |
| False alarms, benign replay | 0 | **0** | `python scripts/replay.py --scenario busy-but-safe` |
| Tick latency, 14 zones | < 500 ms | **2.9 ms** mean, 11.3 ms p95 | same |
| Counterfactual sweep | < 3 s | **306 ms**, 23 candidates | `GET /v1/interventions/recommend?zone=Z05` |
| Simulated population | ≥ 40,000 | **42,000** | `data/scenarios/darshan-surge.yaml` |
| Corroborating modalities on the critical zone | ≥ 2 | **3** | `GET /v1/state` |
| Languages | 8 | **8** | compiler-enforced in `lib/i18n.ts` |
| Automated tests | — | **462** | `pytest -q` |

---

## 6. How to produce the submission artefacts

### The pitch deck as a PDF

```sh
open docs/deck/index.html          # or xdg-open / start
# Cmd/Ctrl-P → Destination: Save as PDF → Layout: Landscape
#            → Margins: None → Background graphics: ON
```

The print stylesheet sets an explicit 1600×900 page box, so this produces
exactly **ten pages, one slide each**, 16:9, with the dark background intact.
Verified by rendering: 10 pages, `MediaBox 1200×675 pt`.

Headless, if you prefer:

```sh
chrome --headless --no-pdf-header-footer \
       --print-to-pdf=CrowdShield-Deck.pdf docs/deck/index.html
```

### The architecture diagram as an image

Already rendered to [`assets/architecture.png`](assets/architecture.png).
To regenerate after editing the Mermaid source in `ARCHITECTURE.md`:

```sh
npx @mermaid-js/mermaid-cli -i docs/assets/architecture.mmd \
    -o docs/assets/architecture.png -w 2000 -b '#0b0f14'
```

### The API reference

```sh
python apps/api/scripts/gen_api_docs.py           # regenerate
python apps/api/scripts/gen_api_docs.py --check   # fail if stale
```

### The demo video

Follow [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md). Record locally, in segments, with
`/v1/sim/control` to put the venue back on any beat exactly — allowing about
2.5 s of real time per simulated minute for the seek, and running it between
takes rather than on camera. `DEMO_SCRIPT.md` §1 has the measured timings.

---

## 7. Final pre-submit checklist

Run in order. Each is one command.

```sh
# 1. Everything still passes
cd apps/api && .venv/bin/python -m pytest -q                 # 462 passed
.venv/bin/python scripts/gen_api_docs.py --check              # API.md current

# 2. The headline numbers still hold
.venv/bin/python scripts/replay.py                            # 8.6 min lead
.venv/bin/python scripts/replay.py --scenario busy-but-safe   # 0 alerts
.venv/bin/python scripts/replay.py --intervene Z05@21.5       # ledger intact

# 3. Both frontends
cd apps/dashboard && npm run build && npm run lint
cd apps/mobile && npx tsc --noEmit && npx expo export --platform android

# 4. No secret has crept in
git log --all -p | grep -E 'sk-ant-|sk-or-v1-|AIza[A-Za-z0-9_-]{30}'   # no output
git ls-files | grep -E '\.env$'                                        # no output
```

- [ ] All of the above green
- [ ] Deck exported to PDF, 10 pages, opens on a machine with no network
- [ ] Demo video recorded and under ~3:00
- [ ] Architecture diagram attached in whatever format the submission form wants
- [ ] Repository default branch is the one that demos
- [ ] Submitted **with time to spare**

---

## 8. Where everything is

```
README.md                        Run instructions, the honest state of it
config.yaml                      Every calibration constant in the system
docs/
  PRD.md                         The build contract
  ARCHITECTURE.md          8.2   The architecture diagram + module map
  TECH_CHOICES.md          8.3   Every stack decision and what it cost
  PRIVACY_AND_COMPLIANCE.md 8.3  Controls matrix, DPDP mapping, runnable checks
  API.md                   8.3   Generated from OpenAPI
  DEMO_SCRIPT.md           8.6   The video, shot by shot
  SUBMISSION.md            8.7   This file
  deck/index.html          8.5   The pitch deck
  assets/                        Rendered diagrams
  RISK_MODEL.md                  How risk is scored and calibrated
  INTERVENTIONS.md               The counterfactual engine
  AI_LAYER.md                    The copilot and what is verified live
  COMPANION.md                   The mobile app and its privacy boundary
apps/api  apps/dashboard  apps/mobile
data/venue  data/scenarios  data/calib
```
