# CrowdShield Core

FastAPI backend. Serves the digital twin, runs the Cell Transmission Model
crowd simulator, fuses observations into per-zone state, scores crush risk,
gates alerts, and streams all of it live over WebSocket. Real sensor fusion
(mesh/vision), the intervention engine, and the AI layer are later phases —
see `docs/PRD.md`.

The risk model, its calibration and its measured behaviour are written up in
[`docs/RISK_MODEL.md`](../../docs/RISK_MODEL.md).

## Run

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-dev.txt
uvicorn app.main:app --reload --port 8000
```

`GET /healthz` should return `{"ok": true, "venue": "mela-ground"}`.

## Test

```sh
pytest tests/ -v
```

95 tests. The twin graph (connectivity, the East-Corridor cut-vertex invariant
the scripted scenario depends on), the CTM engine (congestion timing,
population conservation, event application, reset correctness, and the
calibrated kinematics it emits), the risk engine (the score and its
decomposition, level hysteresis, both TTC estimators), the alert gate
(persistence, corroboration, hysteresis, lifecycle), and the HTTP/WS surface.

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
```

Same pipeline the server runs, headless, with timings.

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
  twin: the causal TTC estimator, and the machinery Phase 5's counterfactual
  sweep is built on
- `app/store.py` — in-memory fused state + history ring buffer; the ingest
  function every sensing lane goes through (`ingest_observations`)
- `app/risk.py` — the per-zone state vector, the Crush Risk Score and its
  factor decomposition, risk levels with hysteresis, Time-To-Critical
- `app/alerting.py` — the three-gate alert filter and the alert lifecycle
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

The `test_population_is_conserved` test also had to be corrected once bug #1
was fixed: it assumed no one ever exits the venue, which stopped being true
the moment outbound population could actually complete the loop and leave via
Gate 4 — the fix was to also track `cumulative_departures` and assert
`occupied + departed == arrived`, not `occupied == arrived`.
