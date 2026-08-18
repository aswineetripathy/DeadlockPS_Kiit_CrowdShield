# CrowdShield Core

FastAPI backend. Phase 0/1 scope: serves the digital twin, runs the Cell
Transmission Model crowd simulator, fuses observations into per-zone state,
and streams it live over WebSocket. Risk scoring, real sensor fusion (mesh/
vision), the intervention engine, and the AI layer are later phases — see
`docs/PRD.md`.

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

18 tests cover the twin graph (connectivity, the East-Corridor cut-vertex
invariant the scripted scenario depends on) and the CTM engine (congestion
timing, population conservation, event application, reset correctness).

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
- `app/store.py` — in-memory fused state + history ring buffer; the ingest
  function every sensing lane goes through (`ingest_observations`)
- `app/main.py` — the FastAPI app, WS hub, background tick loop, sim control

Scenario: `data/scenarios/darshan-surge.yaml` — reproduced verbatim from
PRD §5.4.

## Two real bugs found and fixed while building this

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

The `test_population_is_conserved` test also had to be corrected once bug #1
was fixed: it assumed no one ever exits the venue, which stopped being true
the moment outbound population could actually complete the loop and leave via
Gate 4 — the fix was to also track `cumulative_departures` and assert
`occupied + departed == arrived`, not `occupied == arrived`.
