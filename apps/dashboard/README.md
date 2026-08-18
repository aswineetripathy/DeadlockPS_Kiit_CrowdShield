# CrowdShield Command

The control-room dashboard. Vite + React + TypeScript + Tailwind + MapLibre GL JS.

Phase 0/1 scope: renders the venue twin, connects to `WS /v1/stream` for live
zone state, and drives the simulator via a transport bar (`/v1/sim/control`).
Risk scoring/alerting, the intervention engine, and the AI copilot are later
phases — see `docs/PRD.md`.

## Run

```sh
npm install
npm run dev       # http://localhost:5173, proxies /v1 + /v1/stream to :8000
```

Requires `apps/api` running on `localhost:8000` (see its README).

## Structure

- `src/types.ts` — mirrors `apps/api/app/schemas.py`; keep field names identical
- `src/lib/api.ts` — REST client for `/v1/*`
- `src/hooks/useLiveStream.ts` — owns the `WS /v1/stream` connection
- `src/lib/geo.ts` — the same equirectangular projection as `scripts/gen_twin.py`,
  read from the twin's own `origin_lon`/`origin_lat` rather than a hardcoded copy
- `src/lib/risk.ts` — density → level/color mapping (PRD §6.4 thresholds; a
  Phase-1 stand-in for the real CRS-based levels Phase 2 adds)
- `src/lib/particles.ts` — advects dots along each zone's live velocity vector
- `src/components/MapView.tsx` — MapLibre map, zone polygons, particle overlay
- `src/components/TransportBar.tsx` — play/pause/seek/speed
- `src/components/ZoneList.tsx` — zones ranked by density (stand-in for the
  Phase 4 Risk Board, which ranks by CRS)

## A real bug found here, for the record

MapLibre GL v6 resolves its Web Worker script from `import.meta.url` of its
own module; under Vite's dev transform that doesn't resolve to a real `http(s)`
URL, so the worker never starts and the map silently never finishes loading —
no thrown error, sources just never process. Fixed in `MapView.tsx` by
resolving the worker asset explicitly via Vite's `?url` import and calling
`setWorkerUrl()`. This affects the production build too, not just dev.
