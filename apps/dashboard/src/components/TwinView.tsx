import { useState } from "react";
import { CartesianGrid, Line, LineChart, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../lib/api";
import { LEVEL_COLOR, LEVEL_ICON, LEVEL_LABEL, levelOf } from "../lib/risk";
import type { InterventionAction, InterventionOutcome, TwinVenue, ZoneState } from "../types";

interface Props {
  twin: TwinVenue;
  zones: Record<string, ZoneState>;
}

/** PRD §9.2's **Twin / What-if** view: "free-form scenario sandbox — change
 * gate states, run the sim, compare outcomes. Pre-event planning tool."
 *
 * Command answers "what should I do *now*", against a live alert, with the
 * engine choosing the candidates. This answers the other question: "what
 * would happen if we did X", where X is whatever the planner wants to try,
 * including things the recommendation sweep would never rank highly because
 * they are expensive or slow. Both go through the same
 * `POST /v1/interventions/simulate`, so a plan rehearsed here is scored by
 * exactly the physics that will score it on the night.
 *
 * The composer is a list rather than the mockup's drag-and-drop: an action
 * is a *typed* thing with a target and parameters (PRD §7.1), and every
 * legal combination is enumerable from the twin. Dragging a gate would be a
 * prettier way to express a smaller set of the same intentions. */
export function TwinView({ twin, zones }: Props) {
  const [zoneId, setZoneId] = useState<string>("Z05");
  const [chosen, setChosen] = useState<InterventionAction[]>([]);
  const [outcome, setOutcome] = useState<InterventionOutcome | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const catalogue = buildCatalogue(twin);
  const picked = new Set(chosen.map(actionKey));

  function toggle(action: InterventionAction) {
    setOutcome(null);
    setChosen((prev) =>
      picked.has(actionKey(action))
        ? prev.filter((a) => actionKey(a) !== actionKey(action))
        : // One action per twin element: "meter G3 to 6/s" and "hold entry
          // at G3" are not a combined plan, they are one of them winning.
          [...prev.filter((a) => a.target !== action.target), action],
    );
  }

  async function run() {
    if (chosen.length === 0) return;
    setBusy(true);
    setError(null);
    try {
      setOutcome(await api.simulateIntervention(zoneId, chosen));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  const chartData = outcome
    ? mergeCurves(
        outcome.baseline.trajectory.map((p) => ({ x: p.t_min_ahead, baseline: p.crs })),
        outcome.projected.trajectory.map((p) => ({ x: p.t_min_ahead, planned: p.crs })),
      )
    : [];

  return (
    <div className="mx-auto max-w-5xl p-6">
      <h1 className="mb-1 text-lg font-semibold text-white/90">Twin / What-if</h1>
      <p className="mb-6 text-sm text-white/50">
        Rehearse a plan against the venue as it stands right now. Nothing here changes anything — it runs the same
        15-minute counterfactual the recommendation engine runs, on a private copy of the twin.
      </p>

      <div className="mb-4 flex flex-wrap items-end gap-3 rounded border border-white/10 p-4">
        <label className="flex flex-col gap-1 text-[11px] uppercase tracking-wide text-white/40">
          Zone under study
          <select
            value={zoneId}
            onChange={(e) => {
              setZoneId(e.target.value);
              setOutcome(null);
            }}
            className="rounded border border-white/15 bg-[#0b1016] px-2 py-1.5 text-sm normal-case tracking-normal text-white/90"
          >
            {twin.zones.map((z) => (
              <option key={z.id} value={z.id}>
                {z.name} ({z.id})
              </option>
            ))}
          </select>
        </label>
        <div className="flex flex-col gap-1 text-[11px] uppercase tracking-wide text-white/40">
          Right now
          <span className="flex items-center gap-2 py-1.5 text-sm normal-case tracking-normal">
            <span
              className="rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase"
              style={{
                background: `${LEVEL_COLOR[levelOf(zones[zoneId])]}22`,
                color: LEVEL_COLOR[levelOf(zones[zoneId])],
              }}
            >
              <span aria-hidden="true">{LEVEL_ICON[levelOf(zones[zoneId])]}</span> {LEVEL_LABEL[levelOf(zones[zoneId])]}
            </span>
            <span className="font-mono tabular-nums text-white/70">
              CRS {Math.round(zones[zoneId]?.crs ?? 0)} · {(zones[zoneId]?.density ?? 0).toFixed(2)} p/m²
            </span>
          </span>
        </div>
        <button
          onClick={run}
          disabled={busy || chosen.length === 0}
          className="ml-auto rounded bg-[#56ccf2]/15 px-3 py-1.5 text-sm font-medium text-[#56ccf2] transition hover:bg-[#56ccf2]/25 disabled:opacity-40"
        >
          {busy ? "Projecting…" : `▶ Run ${chosen.length || ""} action${chosen.length === 1 ? "" : "s"}`.trim()}
        </button>
        {chosen.length > 0 && (
          <button
            onClick={() => {
              setChosen([]);
              setOutcome(null);
            }}
            className="rounded px-2 py-1.5 text-xs text-white/40 transition hover:bg-white/5 hover:text-white/70"
          >
            clear
          </button>
        )}
      </div>

      {error && <div className="mb-4 rounded border border-[#eb5757]/40 px-4 py-2 text-xs text-[#eb5757]">{error}</div>}

      {outcome && (
        <div className="mb-4 rounded border border-white/10 p-4">
          <div className="mb-3 flex flex-wrap items-baseline gap-x-4 gap-y-1">
            <span className="text-[11px] font-medium uppercase tracking-wide text-white/40">Projected outcome</span>
            <span className="font-mono text-xs text-white/50">
              {outcome.horizon_min.toFixed(0)} min horizon · {twin.zones.find((z) => z.id === outcome.zone_id)?.name}
            </span>
          </div>
          <div className="mb-4 grid grid-cols-2 gap-2 sm:grid-cols-4">
            <Stat label="peak CRS, do nothing" value={Math.round(outcome.baseline.peak_crs_zone).toString()} />
            <Stat
              label="peak CRS, with plan"
              value={Math.round(outcome.projected.peak_crs_zone).toString()}
              good={outcome.projected.peak_crs_zone < outcome.baseline.peak_crs_zone}
            />
            <Stat
              label="venue peak pressure"
              value={fmtPct(outcome.delta.peak_pressure_pct)}
              good={outcome.delta.peak_pressure_pct < 0}
            />
            <Stat
              label="lead time"
              value={fmtMin(outcome.delta.ttc_gained_min)}
              good={outcome.delta.ttc_gained_min > 0}
            />
          </div>
          <div className="h-52">
            <ResponsiveContainer width="100%" height="100%">
              <LineChart data={chartData} margin={{ top: 4, right: 12, bottom: 0, left: -14 }}>
                <CartesianGrid stroke="#ffffff0f" vertical={false} />
                <XAxis
                  dataKey="x"
                  type="number"
                  domain={[0, outcome.horizon_min]}
                  tickFormatter={(v: number) => `+${Math.round(v)}m`}
                  stroke="#ffffff40"
                  tick={{ fontSize: 10 }}
                />
                <YAxis domain={[0, 100]} stroke="#ffffff40" tick={{ fontSize: 10 }} width={28} />
                <Tooltip
                  contentStyle={{ background: "#0e141b", border: "1px solid #ffffff1a", fontSize: 11 }}
                  labelFormatter={(v) => (typeof v === "number" ? `+${v.toFixed(1)} min` : "")}
                  formatter={(value, key) => [
                    typeof value === "number" ? Math.round(value) : value,
                    key === "baseline" ? "do nothing" : "with plan",
                  ]}
                />
                <ReferenceLine y={55} stroke="#f2994a55" strokeDasharray="3 3" label={{ value: "alert", fontSize: 9, fill: "#f2994a" }} />
                <Line type="monotone" dataKey="baseline" stroke="#ffffff99" strokeWidth={1.5} strokeDasharray="4 3" dot={false} isAnimationActive={false} connectNulls />
                <Line type="monotone" dataKey="planned" stroke="#56ccf2" strokeWidth={2} dot={false} isAnimationActive={false} connectNulls />
              </LineChart>
            </ResponsiveContainer>
          </div>
          <div className="flex items-center gap-3 px-1 text-[10px] text-white/40">
            <span className="flex items-center gap-1">
              <span className="h-0.5 w-3 border-t border-dashed border-white/60" /> do nothing
            </span>
            <span className="flex items-center gap-1 text-[#56ccf2]">
              <span className="h-0.5 w-3 bg-[#56ccf2]" /> with plan
            </span>
          </div>
        </div>
      )}

      <div className="rounded border border-white/10 p-4">
        <div className="mb-3 text-[11px] font-medium uppercase tracking-wide text-white/40">
          Actions <span className="normal-case tracking-normal text-white/25">· effect sizes for marshals and broadcasts are practice-based estimates</span>
        </div>
        <div className="grid gap-4 sm:grid-cols-2">
          {catalogue.map(([group, actions]) => (
            <div key={group}>
              <div className="mb-1.5 text-[10px] uppercase tracking-wide text-white/30">{group}</div>
              <ul className="flex flex-col gap-1">
                {actions.map((action) => {
                  const on = picked.has(actionKey(action));
                  return (
                    <li key={actionKey(action)}>
                      <button
                        onClick={() => toggle(action)}
                        className={`w-full rounded border px-2.5 py-1.5 text-left text-xs transition ${
                          on
                            ? "border-[#56ccf2]/60 bg-[#56ccf2]/10 text-[#56ccf2]"
                            : "border-white/10 text-white/60 hover:bg-white/5 hover:text-white/90"
                        }`}
                      >
                        {on ? "✓ " : ""}
                        {action.label}
                      </button>
                    </li>
                  );
                })}
              </ul>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

function Stat({ label, value, good }: { label: string; value: string; good?: boolean }) {
  return (
    <div className="rounded border border-white/10 bg-white/[0.02] px-2.5 py-2">
      <div className="text-[10px] uppercase tracking-wide text-white/40">{label}</div>
      <div className="font-mono text-base tabular-nums" style={{ color: good === undefined ? "#e8edf2" : good ? "#3ddc84" : "#ffffff88" }}>
        {value}
      </div>
    </div>
  );
}

function actionKey(a: InterventionAction): string {
  return `${a.type}:${a.target}:${JSON.stringify(a.params)}`;
}

/** Every action the venue's configuration currently permits, grouped for a
 * planner rather than ranked for an operator. The labels are composed the
 * same way `app/interventions.py::describe` composes them, and the server
 * re-derives its own before anything is dispatched — so a hand-built action
 * still reaches a marshal as a sentence. */
function buildCatalogue(twin: TwinVenue): [string, InterventionAction[]][] {
  const name = (zid: string) => twin.zones.find((z) => z.id === zid)?.name ?? zid;
  const gates: InterventionAction[] = [];
  const passages: InterventionAction[] = [];
  const people: InterventionAction[] = [];

  for (const g of twin.gates) {
    if (g.kind === "entry" && g.state !== "closed") {
      gates.push(act("CLOSE_GATE", g.id, {}, `Hold entry at ${g.name}`));
      for (const fraction of [0.5, 0.25]) {
        const rate = Math.round(g.max_throughput_pps * fraction * 10) / 10;
        gates.push(act("METER_GATE", g.id, { rate_pps: rate }, `Meter ${g.name} to ${rate} persons/s`));
      }
    } else if (g.kind === "exit" && g.state === "closed") {
      gates.push(
        g.emergency
          ? act("OPEN_EMERGENCY_EXIT", g.id, {}, `Open ${g.name}`)
          : act("OPEN_GATE", g.id, {}, `Open ${g.name} (${name(g.zone_id)})`),
      );
    }
  }

  for (const e of twin.edges) {
    const a = name(e.from);
    const b = name(e.to);
    if (e.state === "closed") {
      passages.push(act("DIVERT", e.id, {}, `Open the ${a} → ${b} passage as a relief route`));
    } else if (e.bidirectional && e.state === "open") {
      passages.push(act("ONE_WAY", e.id, { direction: "fwd" }, `Make ${a} → ${b} one-way inbound`));
      passages.push(act("ONE_WAY", e.id, { direction: "rev" }, `Make ${b} → ${a} one-way outbound`));
    }
  }

  for (const z of twin.zones) {
    people.push(act("DEPLOY_MARSHALS", z.id, { marshals: 8 }, `Send 8 marshals to ${z.name}`));
    people.push(act("BROADCAST", z.id, {}, `Announce congestion at ${z.name} and hold arrivals back`));
  }

  return [
    ["Gates", gates],
    ["Passages", passages],
    ["People", people],
  ];
}

function act(
  type: InterventionAction["type"],
  target: string,
  params: Record<string, string | number>,
  label: string,
): InterventionAction {
  // `cost` is the server's to assign from config.yaml; it is echoed back on
  // the response and is not something a client gets to decide.
  return { type, target, params, label, cost: 0 };
}

function mergeCurves(...series: Record<string, number>[][]): Record<string, number>[] {
  const byX = new Map<number, Record<string, number>>();
  for (const points of series) {
    for (const point of points) {
      byX.set(point.x, { ...(byX.get(point.x) ?? { x: point.x }), ...point });
    }
  }
  return [...byX.values()].sort((a, b) => a.x - b.x);
}

function fmtPct(v: number): string {
  return Math.abs(v) < 0.5 ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(0)}%`;
}

function fmtMin(v: number): string {
  return Math.abs(v) < 0.1 ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)} min`;
}
