import { useEffect, useState } from "react";
import { CartesianGrid, Line, ComposedChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../lib/api";
import { DRIVER_COLOR, DRIVER_LABEL, LEVEL_COLOR, LEVEL_ICON, LEVEL_LABEL, levelOf, SOURCE_KIND_COLOR, sourceKind } from "../lib/risk";
import type { ForecastPoint, TwinVenue, ZoneForecast, ZoneState } from "../types";

const POLL_MS = 4000;

/** A counterfactual curve drawn over the live one (PRD task 5.6, §7.4).
 *
 * `anchorSimMin` is the scenario time the projection was run from, which is
 * not necessarily now: a preview was computed when the sweep ran, and an
 * approved intervention's promise was made minutes ago. Both trajectories
 * are "minutes ahead of their own anchor", so shifting by the elapsed time
 * is what lands them on the live chart's axis — and it is what lets an
 * operator watch the actual curve track (or miss) the promised one instead
 * of comparing two graphs side by side. */
export interface CurveOverlay {
  kind: "preview" | "promised";
  anchorSimMin: number;
  points: ForecastPoint[];
}

interface Props {
  twin: TwinVenue;
  zoneId: string | null;
  zones: Record<string, ZoneState>;
  overlay?: CurveOverlay | null;
  simTMin?: number | null;
}

interface ChartPoint {
  x: number; // minutes relative to now — negative is history, positive is forecast
  actual?: number;
  predicted?: number;
  preview?: number;
  promised?: number;
}

const OVERLAY_STYLE = {
  preview: { color: "#56ccf2", label: "if approved" },
  promised: { color: "#3ddc84", label: "promised" },
} as const;

/** PRD §9.1 task 4.4 — "never cut": the driver decomposition is the visual
 * proof of the entire technical thesis. Everything here traces to a number
 * the risk engine actually computed; nothing is estimated on the client. */
export function ZoneDrillDown({ twin, zoneId, zones, overlay = null, simTMin = null }: Props) {
  const [history, setHistory] = useState<ZoneState[]>([]);
  const [forecast, setForecast] = useState<ZoneForecast | null>(null);

  useEffect(() => {
    if (!zoneId) return;
    let cancelled = false;
    function poll() {
      if (!zoneId) return;
      Promise.all([api.getZoneHistory(zoneId, "10m"), api.getZoneForecast(zoneId)])
        .then(([h, f]) => {
          if (cancelled) return;
          setHistory(h);
          setForecast(f);
        })
        .catch(() => {});
    }
    poll();
    const id = setInterval(poll, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [zoneId]);

  if (!zoneId) {
    return (
      <div className="flex h-full items-center justify-center text-sm text-white/30">
        Select a zone on the map or risk board to drill in
      </div>
    );
  }

  const zone = twin.zones.find((z) => z.id === zoneId);
  const state = zones[zoneId];
  if (!zone) return null;

  const level = levelOf(state);
  const drivers = Object.entries(state?.drivers ?? {}).sort((a, b) => b[1] - a[1]);

  const nowMs = state ? new Date(state.ts).getTime() : Date.now();
  const actualPoints: ChartPoint[] = history.map((h) => ({
    x: (new Date(h.ts).getTime() - nowMs) / 60000,
    actual: h.crs,
  }));
  const bridge: ChartPoint = { x: 0, actual: state?.crs, predicted: state?.crs };
  const predictedPoints: ChartPoint[] = (forecast?.trajectory ?? []).map((p) => ({
    x: p.t_min_ahead,
    predicted: p.crs,
  }));
  const earliest = actualPoints.length ? actualPoints[0].x : 0;
  const shift = overlay && simTMin !== null ? simTMin - overlay.anchorSimMin : 0;
  const overlayPoints: ChartPoint[] = (overlay?.points ?? [])
    .map((p) => ({ x: p.t_min_ahead - shift, value: p.crs }))
    .filter((p) => p.x >= earliest)
    .map(({ x, value }) => (overlay!.kind === "preview" ? { x, preview: value } : { x, promised: value }));

  const chartData = [...actualPoints, bridge, ...predictedPoints, ...overlayPoints].sort((a, b) => a.x - b.x);

  return (
    <div className="flex h-full flex-col overflow-y-auto p-4">
      <div className="mb-3 flex shrink-0 items-center justify-between">
        <div>
          <div className="text-sm font-semibold text-white/90">
            {zone.name} <span className="font-mono text-xs font-normal text-white/40">{zone.id}</span>
          </div>
          <div className="text-[11px] text-white/40">Zone drill-down</div>
        </div>
        <span
          className="rounded px-2 py-0.5 font-mono text-[11px] font-semibold uppercase tracking-wide"
          style={{ background: `${LEVEL_COLOR[level]}22`, color: LEVEL_COLOR[level] }}
        >
          <span aria-hidden="true">{LEVEL_ICON[level]}</span> {LEVEL_LABEL[level]}
        </span>
      </div>

      {/* Metric tiles — ρ, P, div.v (PRD §9.1's mockup) */}
      <div className="mb-4 grid shrink-0 grid-cols-3 gap-2">
        <MetricTile label="Density ρ" value={state ? `${state.density.toFixed(2)}` : "—"} unit="p/m²" />
        <MetricTile label="Pressure P" value={state ? state.pressure.toFixed(3) : "—"} unit="s⁻²" />
        <MetricTile label="Divergence ∇·v" value={state ? state.divergence.toFixed(3) : "—"} unit="s⁻¹" />
      </div>

      {/* Actual-vs-predicted CRS chart */}
      <div className="mb-4 h-40 shrink-0 rounded border border-white/10 bg-white/[0.02] p-2">
        <ResponsiveContainer width="100%" height="100%">
          <ComposedChart data={chartData} margin={{ top: 4, right: 8, bottom: 0, left: -16 }}>
            <CartesianGrid stroke="#ffffff0f" vertical={false} />
            <XAxis
              dataKey="x"
              tickFormatter={(v: number) => (v === 0 ? "now" : `${v > 0 ? "+" : ""}${Math.round(v)}m`)}
              stroke="#ffffff40"
              tick={{ fontSize: 10 }}
              type="number"
              domain={["dataMin", "dataMax"]}
            />
            <YAxis domain={[0, 100]} stroke="#ffffff40" tick={{ fontSize: 10 }} width={28} />
            <Tooltip
              contentStyle={{ background: "#0e141b", border: "1px solid #ffffff1a", fontSize: 11 }}
              labelFormatter={(v) => (typeof v !== "number" ? "" : v === 0 ? "now" : `${v > 0 ? "+" : ""}${v.toFixed(1)} min`)}
              formatter={(value, key) => [
                typeof value === "number" ? Math.round(value) : value,
                key === "actual"
                  ? "actual CRS"
                  : key === "predicted"
                    ? "predicted CRS"
                    : `${OVERLAY_STYLE[key as "preview" | "promised"].label} CRS`,
              ]}
            />
            <ReferenceLine x={0} stroke="#ffffff2a" strokeDasharray="2 2" />
            <ReferenceLine y={55} stroke="#f2994a55" strokeDasharray="3 3" label={{ value: "alert", fontSize: 9, fill: "#f2994a" }} />
            {/* `connectNulls` is load-bearing, not cosmetic. Each series is
                sampled on its own x positions — history every 2 s, the
                forecast every 10 s, an overlay on its own anchor's clock —
                so once they are merged into one sorted array every point
                carries exactly one series' value and `undefined` for the
                rest. Without it Recharts reads those as genuine gaps and
                draws each curve as a row of disconnected points: the moment
                a preview overlay appeared, the forecast line silently
                vanished too. */}
            <Line type="monotone" dataKey="actual" stroke="#3ddc84" strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
            <Line
              type="monotone"
              dataKey="predicted"
              stroke="#ffffff99"
              strokeWidth={1.5}
              strokeDasharray="4 3"
              dot={false}
              isAnimationActive={false}
              connectNulls
            />
            {overlay && (
              <Line
                type="monotone"
                dataKey={overlay.kind}
                stroke={OVERLAY_STYLE[overlay.kind].color}
                strokeWidth={2}
                strokeDasharray="5 3"
                dot={false}
                isAnimationActive={false}
                connectNulls
              />
            )}
          </ComposedChart>
        </ResponsiveContainer>
        <div className="flex items-center gap-3 px-1 text-[10px] text-white/40">
          <span className="flex items-center gap-1">
            <span className="h-0.5 w-3 bg-[#3ddc84]" /> actual
          </span>
          <span className="flex items-center gap-1">
            <span className="h-0.5 w-3 border-t border-dashed border-white/60" /> predicted
          </span>
          {overlay && (
            <span className="flex items-center gap-1" style={{ color: OVERLAY_STYLE[overlay.kind].color }}>
              <span
                className="h-0.5 w-3 border-t border-dashed"
                style={{ borderColor: OVERLAY_STYLE[overlay.kind].color }}
              />
              {OVERLAY_STYLE[overlay.kind].label}
            </span>
          )}
        </div>
      </div>

      {/* Driver decomposition — the visual proof of the thesis */}
      <div className="mb-4 shrink-0">
        <div className="mb-1.5 text-[11px] font-medium uppercase tracking-wide text-white/40">Drivers</div>
        <div className="mb-2 flex h-2.5 overflow-hidden rounded-full bg-white/5">
          {drivers.map(([factor, share]) => (
            <div key={factor} style={{ width: `${share * 100}%`, background: DRIVER_COLOR[factor] ?? "#ffffff40" }} />
          ))}
        </div>
        <div className="flex flex-col gap-1">
          {drivers
            .filter(([, share]) => share > 0.001)
            .map(([factor, share]) => (
              <div key={factor} className="flex items-center gap-2 text-xs">
                <span className="h-2 w-2 shrink-0 rounded-sm" style={{ background: DRIVER_COLOR[factor] ?? "#ffffff40" }} />
                <span className="min-w-0 flex-1 truncate text-white/70">{DRIVER_LABEL[factor] ?? factor}</span>
                <span className="font-mono tabular-nums text-white/50">{Math.round(share * 100)}%</span>
              </div>
            ))}
        </div>
      </div>

      {/* Sources */}
      <div className="shrink-0">
        <div className="mb-1.5 flex items-center justify-between text-[11px] font-medium uppercase tracking-wide text-white/40">
          <span>Sources</span>
          <span className="font-mono normal-case tracking-normal text-white/50">
            confidence {Math.round((state?.confidence ?? 0) * 100)}%
            {state?.modalities_agree ? " · agree ✓" : ""}
          </span>
        </div>
        <div className="flex flex-wrap gap-1.5">
          {(state?.sources ?? []).map((source) => {
            const kind = sourceKind(source);
            return (
              <span
                key={source}
                className="rounded px-1.5 py-0.5 font-mono text-[10px]"
                style={{ background: `${SOURCE_KIND_COLOR[kind]}22`, color: SOURCE_KIND_COLOR[kind] }}
              >
                {source}
              </span>
            );
          })}
          {(!state || state.sources.length === 0) && <span className="text-xs text-white/25">no sources reporting</span>}
        </div>
      </div>
    </div>
  );
}

function MetricTile({ label, value, unit }: { label: string; value: string; unit: string }) {
  return (
    <div className="rounded border border-white/10 bg-white/[0.02] px-2.5 py-2">
      <div className="text-[10px] uppercase tracking-wide text-white/40">{label}</div>
      <div className="font-mono text-base tabular-nums text-white/90">
        {value} <span className="text-xs text-white/40">{unit}</span>
      </div>
    </div>
  );
}
