# CrowdShield Core

FastAPI backend. Serves the digital twin, runs the Cell Transmission Model
crowd simulator, fuses phone-mesh, vision, simulator and citizen-report
observations into per-zone state, scores crush risk, gates alerts, ranks
counterfactual interventions, routes people around danger, drives the AI
layer, and streams all of it live over WebSocket.

Three companion write-ups:

- [`docs/RISK_MODEL.md`](../../docs/RISK_MODEL.md) — how risk is scored, how
  it is calibrated, and what it measures
- [`docs/INTERVENTIONS.md`](../../docs/INTERVENTIONS.md) — the counterfactual
  engine, its ranking function, and what approving an option actually does
- [`docs/AI_LAYER.md`](../../docs/AI_LAYER.md) — the copilot and its tools,
  multilingual broadcast, incident clustering, and §7's account of what is
  verified without credentials and what is not

The AI layer runs on Anthropic or on a free OpenRouter model, selected with
`AI_PROVIDER` plus that provider's key (`ANTHROPIC_API_KEY`, or
`OPENROUTER_API_KEY` with an optional `OPENROUTER_MODEL`). Without either the
server runs normally and `GET /v1/ai/status` says what is missing.

## Run

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

`GET /healthz` should return `{"ok": true, "venue": "mela-ground"}`.

**`--host 0.0.0.0` is not optional if a phone is involved.** Uvicorn binds
to `127.0.0.1` by default, which is the dev machine and nothing else. The
Companion resolves its API host from the dev server it downloaded its bundle
from, so it will correctly ask `http://<your-lan-ip>:8000` — and get nothing,
on every endpoint, for ever. Check it from another device on the same
network with `curl http://<your-lan-ip>:8000/healthz` before blaming the app;
a host-based firewall (Fedora ships `firewalld` on by default) will block it
even when uvicorn is bound correctly.

## Test

```sh
pytest tests/ -v
```

463 tests — 462 pass, and one (after-action report generation) skips itself
without AI credentials, since the 503 path it would otherwise take is
asserted by its neighbour. The twin graph (connectivity, the East-Corridor
cut-vertex invariant the scripted scenario depends on), the CTM engine (congestion
timing, population conservation, event application, reset correctness, and the
calibrated kinematics it emits), the risk engine (the score and its
decomposition, level hysteresis, both TTC estimators), the alert gate
(persistence, corroboration, hysteresis, lifecycle), the privacy gate and
both sensing lanes, the intervention engine (action legality, twin effects,
venue-wide ranking, the approval fan-out), risk-weighted routing (including
that A\*'s heuristic is admissible and its answer matches an exhaustive
search), the AI layer (the cached brief's byte-stability, the tool surface and its
proposal gate, the copilot's SSE protocol, the broadcast rules, incident
clustering and the manual sensing lane), and the HTTP/WS surface. The
Anthropic SDK is replaced by a fake throughout — see `docs/AI_LAYER.md` §7
for what that leaves unverified.

`tests/test_scenarios.py` replays both full scenarios through the real
pipeline and asserts the two numbers Phase 2 is judged on — alert lead time on
`darshan-surge` and zero false alarms on `busy-but-safe`. It takes ~25 s, and
measuring them on anything other than the real code path would not be
measuring them.

## Measure a scenario

```sh
python scripts/replay.py                          # the surge — lead time
python scripts/replay.py --scenario busy-but-safe # the control — false alarms
python scripts/replay.py --trace --zone Z05       # per-minute trace
python scripts/replay.py --multimodal             # + mesh/vision lanes
python scripts/replay.py --intervene Z05@21.5     # sweep, approve #1, measure
```

Same pipeline the server runs, headless, with timings. `--intervene` runs the
counterfactual sweep at a chosen moment, approves a ranked option, and reports
what was predicted against what actually happened (PRD §7.4).

## Regenerating the venue

`data/venue/mela-ground.twin.json` is generated, not hand-edited:

```sh
python scripts/gen_twin.py
```

Edit the `ZONE_DEFS`/`EDGE_DEFS`/`GATE_DEFS` tables in that script, not the
JSON directly — it's authored as rectangles in local metres and projected,
which is how the venue's East-Corridor-as-bottleneck geometry stays exact
(PRD §4.2's worked example: 720 m², 6m × 120m).

## Structure

- `config.yaml` (repo root) — every calibration constant in the system
  (PRD Appendix B). Loaded and validated by `app/config.py`; a typo fails at
  startup rather than silently falling back to a default
- `app/schemas.py` — the frozen contracts (`Observation`, `ZoneState`,
  `Alert`, twin models, scenario models, WS messages). Change with care —
  every other module and both frontends depend on these shapes.
- `app/twin.py` — loads the venue into a NetworkX graph; capacity, local-metre
  projection (inverse of `scripts/gen_twin.py`, reading the origin from the
  twin itself so there's one source of truth for the projection)
- `app/sim/engine.py` — the CTM simulator (PRD §4.3): two sub-populations
  (inbound/outbound) per zone so counterflow is a first-class, emergent
  quantity, not scripted
- `app/sim/loader.py` — scenario YAML loader, validates gate/edge references
  against the live twin at load time
- `app/sim/propagate.py` — CTM forward propagation over a private copy of the
  twin. `Projector.project()` is *one* code path with two readers: the causal
  TTC estimator, and every counterfactual the intervention engine runs — a
  candidate action is a `Reconfiguration` handed to the same function
- `app/store.py` — in-memory fused state + history ring buffer; the ingest
  function every sensing lane goes through (`ingest_observations`)
- `app/risk.py` — the per-zone state vector, the Crush Risk Score and its
  factor decomposition, risk levels with hysteresis, Time-To-Critical
- `app/alerting.py` — the three-gate alert filter and the alert lifecycle
- `app/tasks.py` — marshal dispatch and the forward-only task lifecycle
- `app/ai/` — the AI layer (PRD §8). `provider.py` defines the provider
  contract and the vendor-neutral `ToolSpec`; `anthropic_provider.py` and
  `openrouter_provider.py` are the two implementations and the only modules
  that touch a vendor API; `client.py` selects one from the environment and
  forwards to it, which is what lets the rest be tested without a network;
  `brief.py` builds the cached, byte-stable system prompt;
  `tools.py` the six copilot tools and the proposal gate; `copilot.py` the
  turn and its SSE protocol; `broadcast.py` the eight-language generation;
  `reports.py` normalisation and the after-action report
- `app/interventions.py` — the counterfactual engine (PRD §7): the legal
  action space enumerated from live twin state, one mutation function used by
  both the sweep and the approval, venue-wide ranking, and the execution
  fan-out
- `app/routing.py` — risk-weighted A* (PRD §4.4), with an admissible
  free-flow-time heuristic and the shortest route returned alongside for
  comparison
- `app/ledger.py` — the append-only SHA-256 hash chain behind `/v1/audit`
- `app/incidents.py` — citizen/marshal reports and their status workflow
- `app/pipeline.py` — the tick path (fuse → score → gate → publish), shared by
  the live server and the headless replay tool so measurements mean something
- `app/main.py` — the FastAPI app, WS hub, background tick loop, sim control

Scenarios in `data/scenarios/`:

- `darshan-surge.yaml` — reproduced verbatim from PRD §5.4. The evening surge,
  the barricade collapse at t=21, the crush that follows.
- `busy-but-safe.yaml` — the control run. Two hours of sustained peak-capacity
  flow with nothing wrong, used to measure the false-alarm rate.

## Bugs found and fixed while building this

1. **`OUTBOUND_NEXT` was missing a `"Z08"` entry.** The darshan-dwell
   mechanic converts inbound→outbound population at the Sanctum, but with no
   next-hop defined for outbound-at-Z08, that population had nowhere to go —
   it piled up at Z08 without bound instead of continuing to the Prasad
   Counter. Caught by manually tracing occupancy, not by a test (the test
   suite's `test_population_is_conserved` was itself too weak at the time —
   see #2). Fixed by adding the missing route; regression test added.
2. **`CTMEngine.reset()` didn't undo scenario-event mutations.** Events
   mutate `twin.edges[...].state` / `.counterflow_ratio` and
   `twin.gates[...].state` in place; `reset()` originally only cleared
   occupancy, so a seek-to-start-and-replay left the barricade edge
   permanently closed from the first run. Fixed by snapshotting and
   restoring twin state in `reset()`; regression test added.
3. **Phase 1's emitted velocity variance was two orders of magnitude off.**
   The engine's own comments flagged that its `speed_var` was not calibrated
   against Helbing's `P_crit` and left it to Phase 2; when Phase 2 arrived it
   turned out an almost-empty corridor was reporting crowd pressure 3.5x the
   turbulence-onset threshold, which would have made the pressure term — the
   heaviest weight in the model — saturate everywhere and reduce the CRS to a
   density threshold with extra steps. Replaced with a three-component
   fluctuation model; the CTM's flow physics is untouched and all of Phase 1's
   tests still pass unchanged. Written up in `docs/RISK_MODEL.md` §9.
4. **The dashboard map painted itself before it had a style to paint on.**
   The stream primes a new client with current state the moment it connects,
   which beats MapLibre finishing its style load, and the colour-update effect
   could only no-op until the style was ready. Previously invisible, because
   you always pressed play and the next tick corrected it. It stopped being
   invisible the moment a scrubbed, paused venue could hold an open RED alert
   over an all-green map.

5. **The live forecast did not inherit an approved intervention's routing.**
   `Projector.project()` re-synced edge and gate state from the live twin
   before every projection, but reset the CTM engine's inbound fallbacks to
   whatever the *candidate* supplied — which, for the live forecast, is
   nothing. So after an operator approved "open Emergency Exit E3", the twin
   was correctly reconfigured and the corridor correctly drained to CRS 2.3,
   while the forecast kept projecting a peak of 74.5 for a crush that could no
   longer happen, and held the alert open over it. Found by watching an alert
   refuse to close in an end-to-end run, not by a test. Fixed by layering a
   candidate's fallbacks *on top of* the live engine's rather than replacing
   them; regression test added
   (`test_the_forecast_projects_the_venue_as_the_intervention_left_it`).
6. **`Twin.sync_configuration_from` did not copy `specific_flow`** — caught
   before it could bite, but worth recording because of how quiet it would
   have been. The counterfactual sweep restores its scratch twin to live
   configuration between candidates, and until Phase 5 nothing ever mutated a
   passage's capacity basis, so copying state and counterflow was enough.
   `DEPLOY_MARSHALS` multiplies `specific_flow` by 1.12; without the fix, one
   marshal candidate's +12% would have leaked into every candidate ranked
   after it and silently inflated the rest of the sweep. The lesson generalises:
   a "sync the configuration" helper has to cover *every* mutable field, not
   the ones today's callers happen to touch.

7. **Recharts 3 draws nothing for `<Bar>` with `<Cell>` children.** The
   Analytics capacity-utilisation chart rendered fourteen empty groups —
   `<g class="recharts-inactive-bar"></g>` with no path inside — while the
   data behind it was correct. It looked like an empty venue rather than a
   broken chart, which is the worst kind of failure for an analytics view.
   Found by opening the page, not by a test. Fixed by splitting into one
   series per risk level with a plain `fill`, which needs no `<Cell>` at all.
8. **A preview overlay made the forecast curve disappear.** The zone
   drill-down merges history, the forecast and any counterfactual overlay
   into one sorted array, so each point carries one series' value and
   `undefined` for the rest. Recharts reads those as genuine gaps: before
   Phase 5 nothing interleaved with the forecast (history is all negative x,
   forecast all positive), so it drew fine — the moment an overlay shared the
   positive half, *both* dashed lines silently collapsed into rows of
   disconnected points. Fixed with `connectNulls`. Found by clicking Preview
   and inspecting the emitted SVG path, which was a string of `M…Z`
   move-and-close commands with no curve segments in it.
9. **The map kept its pre-alert height.** `MapView` resized its canvases on
   `window.resize` only, and an alert strip appearing is a layout change
   without a window change — so the map pane shrank by 66 px, the map canvas
   did not, and the particle overlay (which projects through `map.project()`)
   went 66 px out of register with the polygons it draws inside. The one
   moment this map has to be right is the moment an alert opens. Fixed with a
   `ResizeObserver` on the container, which also covers the seek banner and
   ordinary window resizes.

10. **A seek ran its whole replay on the event loop.** `SimController.seek`
    stepped the engine and pipeline synchronously inside an `async def`, and
    with the synthetic lanes on one tick is ~85 ms of straight-line CPU
    (dense optical flow is 49 ms of it) — so seeking to the crush was ~50 s
    of blocking. Nothing else was served for that whole window: no WebSocket
    ticks, no HTTP, `/healthz` timing out three probes in a row. The portal
    froze solid during exactly the scrub `/v1/sim/control` exists to make
    smooth. `run_locked` already documented this hazard and used
    `asyncio.to_thread` for a 0.2 s sweep; the seek was 250x longer and did
    not. Fixed by moving both `seek` and `tick_once` onto a worker thread
    under the same lock. Measured after: `/healthz` answers in ~1.7 ms
    mid-seek.
11. **The simulator ran slower than the speed the transport bar showed.**
    `_tick_loop` slept a full `tick_seconds / speed` *after* doing the tick
    work, making the real period `work + interval`. Since the work is a
    roughly fixed ~85 ms against an interval that shrinks as speed rises, the
    error grew with the number asked for: 4x measured 3.0x, 8x measured 5.0x,
    16x measured 9.0x. Only 1x was honest. Fixed by pacing against a deadline
    that absorbs the work, resetting from `now` when it has already passed so
    a slow stretch cannot bank a burst of catch-up ticks. Measured after:
    4x -> 4.00x, 8x -> 7.99x, 16x -> 15.99x.
12. **The venue map came up blank about one load in two.** Every check the
    project runs passed, because every one of them checked state and the
    state was correct: `isStyleLoaded()` true, the `zones` source and all
    three layers present, all fourteen features answering
    `queryRenderedFeatures`, centre and zoom right — and not one frame ever
    painted. A single `triggerRepaint()` filled it in instantly with nothing
    else changed, which is what identified it as a scheduling problem rather
    than missing data. A live tick masked it (`paintZones` sets feature
    state, which schedules a repaint), so it only appeared with the simulator
    *paused* — which is the state a seek leaves it in, and the frame the
    whole demo is built around. Hooking `sourcedata`/`isSourceLoaded` was not
    reliable enough; fixed with a short self-cancelling repaint pump after
    load (`apps/dashboard/src/components/MapView.tsx`). Verified over six
    consecutive reloads in the state that used to fail.

The `test_population_is_conserved` test also had to be corrected once bug #1
was fixed: it assumed no one ever exits the venue, which stopped being true
the moment outbound population could actually complete the loop and leave via
Gate 4 — the fix was to also track `cumulative_departures` and assert
`occupied + departed == arrived`, not `occupied == arrived`.
