import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../lib/api";
import { LEVEL_COLOR, LEVEL_LABEL, levelOf } from "../lib/risk";
import type { RiskLevel, TwinVenue, ZoneState } from "../types";

const LEVELS: RiskLevel[] = ["green", "amber", "orange", "red", "critical"];

const POLL_MS = 5000;
const GATE_COLORS = ["#56ccf2", "#bb6bd9", "#f2c94c", "#6fcf97", "#eb5757", "#f2994a"];

/** PRD §9.2's Analytics view: zone trends, gate throughput, capacity
 * utilisation, dwell. Built entirely from existing endpoints — no new
 * backend aggregation, consistent with this being the first thing the
 * PRD's own cut-line sacrifices (§13 Phase 4).
 *
 * "Arrival profile" (the scenario's own scripted inflow schedule) isn't
 * shown: it lives only in `data/scenarios/*.yaml`, never exposed over the
 * API, and reconstructing it from observed throughflow would be a guess
 * presented as a measurement. Capacity utilisation, gate throughput and
 * dwell are all real numbers the risk engine already publishes. */
export function AnalyticsView({ twin, zones }: { twin: TwinVenue; zones: Record<string, ZoneState> }) {
  const gateZoneIds = Array.from(new Set(twin.gates.map((g) => g.zone_id)));
  const [throughput, setThroughput] = useState<Record<string, { t: number; value: number }[]>>({});

  useEffect(() => {
    let cancelled = false;
    function poll() {
      Promise.all(gateZoneIds.map((zid) => api.getZoneHistory(zid, "15m").catch(() => [] as ZoneState[]))).then((results) => {
        if (cancelled) return;
        const next: Record<string, { t: number; value: number }[]> = {};
        results.forEach((history, i) => {
          next[gateZoneIds[i]] = history.map((h) => ({ t: new Date(h.ts).getTime(), value: h.throughflow }));
        });
        setThroughput(next);
      });
    }
    poll();
    const id = setInterval(poll, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [twin]);

  const utilization = twin.zones
    .map((z) => {
      const level = levelOf(zones[z.id]);
      const pct = z.nominal_capacity > 0 ? ((zones[z.id]?.occupancy ?? 0) / z.nominal_capacity) * 100 : 0;
      // The percentage lands on the key named for the zone's risk level, so
      // the bar is drawn by that level's own series (see the chart below).
      return { id: z.id, name: z.name, pct, level, [level]: pct } as Record<string, string | number>;
    })
    .sort((a, b) => (b.pct as number) - (a.pct as number));

  // Merge each gate zone's throughput series onto a shared timestamp axis
  // for one combined chart.
  const allTimes = Array.from(new Set(Object.values(throughput).flatMap((s) => s.map((p) => p.t)))).sort((a, b) => a - b);
  const throughputData = allTimes.map((t) => {
    const row: Record<string, number> = { t };
    for (const zid of gateZoneIds) {
      const point = throughput[zid]?.find((p) => p.t === t);
      if (point) row[zid] = point.value;
    }
    return row;
  });

  return (
    <div className="mx-auto max-w-5xl p-6">
      <h1 className="mb-1 text-lg font-semibold text-white/90">Analytics</h1>
      <p className="mb-6 text-sm text-white/50">Zone trends over the event.</p>

      <div className="mb-6 rounded border border-white/10 p-4">
        <div className="mb-3 text-[11px] font-medium uppercase tracking-wide text-white/40">Capacity utilisation</div>
        <ResponsiveContainer width="100%" height={Math.max(200, utilization.length * 28)}>
          <BarChart data={utilization} layout="vertical" margin={{ left: 8, right: 24, top: 4, bottom: 4 }}>
            <CartesianGrid stroke="#ffffff0f" horizontal={false} />
            <XAxis type="number" domain={[0, 100]} tickFormatter={(v: number) => `${v}%`} stroke="#ffffff40" tick={{ fontSize: 10 }} />
            <YAxis type="category" dataKey="name" width={130} stroke="#ffffff40" tick={{ fontSize: 10 }} />
            <Tooltip
              contentStyle={{ background: "#0e141b", border: "1px solid #ffffff1a", fontSize: 11 }}
              formatter={(v, key) => [
                typeof v === "number" ? `${v.toFixed(0)}%` : v,
                `occupied · ${LEVEL_LABEL[key as RiskLevel] ?? key}`,
              ]}
            />
            {/* One series per risk level rather than one series with <Cell>
                children: Recharts 3 renders Cell-coloured bars into an empty
                group and draws nothing at all. Splitting by level gives the
                same per-bar colour with a plain `fill`, and each datum
                contributes to exactly one series. */}
            {LEVELS.map((level) => (
              <Bar key={level} dataKey={level} stackId="u" fill={LEVEL_COLOR[level]} radius={[0, 3, 3, 0]} isAnimationActive={false} />
            ))}
          </BarChart>
        </ResponsiveContainer>
      </div>

      <div className="mb-6 rounded border border-white/10 p-4">
        <div className="mb-3 text-[11px] font-medium uppercase tracking-wide text-white/40">Gate throughput (persons/s, last 15 min)</div>
        {gateZoneIds.length === 0 ? (
          <div className="py-6 text-center text-xs text-white/30">No gates in this twin</div>
        ) : (
          <ResponsiveContainer width="100%" height={220}>
            <LineChart data={throughputData} margin={{ top: 4, right: 16, bottom: 0, left: -16 }}>
              <CartesianGrid stroke="#ffffff0f" vertical={false} />
              <XAxis
                dataKey="t"
                type="number"
                domain={["dataMin", "dataMax"]}
                tickFormatter={(v: number) => fmtSimClock(v)}
                stroke="#ffffff40"
                tick={{ fontSize: 10 }}
              />
              <YAxis stroke="#ffffff40" tick={{ fontSize: 10 }} width={28} />
              <Tooltip
                contentStyle={{ background: "#0e141b", border: "1px solid #ffffff1a", fontSize: 11 }}
                labelFormatter={(v) => (typeof v === "number" ? fmtSimClock(v) : "")}
              />
              <Legend wrapperStyle={{ fontSize: 11 }} />
              {gateZoneIds.map((zid, i) => (
                <Line
                  key={zid}
                  type="monotone"
                  dataKey={zid}
                  name={twin.zones.find((z) => z.id === zid)?.name ?? zid}
                  stroke={GATE_COLORS[i % GATE_COLORS.length]}
                  dot={false}
                  strokeWidth={1.75}
                  isAnimationActive={false}
                  connectNulls
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        )}
      </div>

      <div className="rounded border border-white/10 p-4">
        <div className="mb-3 text-[11px] font-medium uppercase tracking-wide text-white/40">
          Estimated dwell time <span className="normal-case text-white/25">(occupancy ÷ throughflow — Little's Law)</span>
        </div>
        <div className="grid grid-cols-3 gap-2">
          {twin.zones.map((z) => {
            const s = zones[z.id];
            const dwellS = s && s.throughflow > 0.05 ? s.occupancy / s.throughflow : null;
            return (
              <div key={z.id} className="flex items-center justify-between rounded bg-white/[0.02] px-2.5 py-1.5 text-xs">
                <span className="truncate text-white/60">{z.name}</span>
                <span className="font-mono tabular-nums text-white/80">{dwellS !== null ? `${Math.round(dwellS)}s` : "—"}</span>
              </div>
            );
          })}
        </div>
      </div>
    </div>
  );
}

/** `ZoneState.ts` runs on the simulator's own clock (app/pipeline.py's
 * SIM_CLOCK_EPOCH), not wall-clock — see that module's docstring. Pinning
 * `timeZone: "UTC"` here is what keeps this chart's axis reading as the
 * same clock the server meant, instead of drifting by whatever offset the
 * viewer's local timezone happens to add on top of an epoch that was never
 * meant to represent a real calendar moment. */
function fmtSimClock(ms: number): string {
  return new Date(ms).toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit", second: "2-digit", timeZone: "UTC" });
}
