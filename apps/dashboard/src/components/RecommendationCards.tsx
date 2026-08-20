import { useState } from "react";
import { LEVEL_COLOR } from "../lib/risk";
import type { AppliedIntervention, Recommendation, RecommendationSet } from "../types";

interface Props {
  set: RecommendationSet | null;
  loading: boolean;
  zoneName: string;
  applied: AppliedIntervention[];
  previewId: string | null;
  onPreview: (option: Recommendation | null) => void;
  onApprove: (option: Recommendation) => Promise<void>;
  onDismiss: (optionId: string) => void;
  onRefresh: () => void;
  onAnnounce?: () => void;
}

/** PRD §7.3's card, task 5.5. Three ranked options, each with its predicted
 * deltas, a Preview that draws the counterfactual on the live chart, and an
 * Approve that actually executes.
 *
 * Two deliberate pieces of restraint. Approve is two-step, because one click
 * reconfigures a venue and sends marshals somewhere. And every number here
 * is the server's — the deltas, the curve and the sentence all come from the
 * projection, so there is nothing on this card the ledger will not also
 * record. */
export function RecommendationCards({
  set,
  loading,
  zoneName,
  applied,
  previewId,
  onPreview,
  onApprove,
  onDismiss,
  onRefresh,
  onAnnounce,
}: Props) {
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  const options = (set?.options ?? []).filter((o) => !dismissed.has(o.id));

  function dismiss(id: string) {
    setDismissed((prev) => new Set(prev).add(id));
    if (previewId === id) onPreview(null);
    onDismiss(id);
  }

  return (
    // Capped at half the rail so the risk board — the panel that answers
    // "which zone needs me first" — never collapses to a couple of rows
    // behind a full set of options.
    <div className="flex max-h-[50%] shrink-0 flex-col border-t border-white/10">
      <div className="flex shrink-0 items-center gap-2 border-b border-white/10 px-4 py-2">
        <span className="text-xs font-medium uppercase tracking-wide text-white/40">Recommendations</span>
        {set && <span className="font-mono text-[10px] text-white/25">{zoneName}</span>}
        <div className="ml-auto flex items-center gap-1">
          {onAnnounce && (
            <button
              onClick={onAnnounce}
              className="rounded px-1.5 py-0.5 font-mono text-[10px] text-white/40 transition hover:bg-white/5 hover:text-white/70"
              title="Compose a multilingual announcement for this zone"
            >
              ⌗ announce
            </button>
          )}
          <button
            onClick={onRefresh}
            disabled={loading}
            className="rounded px-1.5 py-0.5 font-mono text-[10px] text-white/40 transition hover:bg-white/5 hover:text-white/70 disabled:opacity-40"
            title="Re-run the counterfactual sweep against the venue as it stands now"
          >
            {loading ? "sweeping…" : "↻ re-run"}
          </button>
        </div>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto">
        {applied.map((iv) => (
          <AppliedRow key={iv.id} intervention={iv} />
        ))}

        {!set && !loading && (
          <p className="px-4 py-3 text-xs text-white/25">
            Options appear here when a zone escalates, or select a zone and re-run the sweep.
          </p>
        )}
        {loading && !set && <p className="px-4 py-3 text-xs text-white/40">Projecting candidate actions…</p>}
        {set && options.length === 0 && !loading && (
          <p className="px-4 py-3 text-xs text-white/40">
            No action improves on doing nothing right now — {set.candidates_evaluated} candidates evaluated.
          </p>
        )}

        {options.map((option) => (
          <Card
            key={option.id}
            option={option}
            previewing={previewId === option.id}
            onPreview={() => onPreview(previewId === option.id ? null : option)}
            onApprove={() => onApprove(option)}
            onDismiss={() => dismiss(option.id)}
          />
        ))}
      </div>

      {set && (
        <div className="shrink-0 border-t border-white/10 px-4 py-1.5 font-mono text-[10px] text-white/25">
          {set.candidates_evaluated} counterfactuals · {set.horizon_min.toFixed(0)} min horizon ·{" "}
          {Math.round(set.sweep_ms)} ms · effect sizes are estimates
        </div>
      )}
    </div>
  );
}

function Card({
  option,
  previewing,
  onPreview,
  onApprove,
  onDismiss,
}: {
  option: Recommendation;
  previewing: boolean;
  onPreview: () => void;
  onApprove: () => Promise<void>;
  onDismiss: () => void;
}) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);

  async function approve() {
    if (!confirming) {
      setConfirming(true);
      return;
    }
    setBusy(true);
    try {
      await onApprove();
    } finally {
      setBusy(false);
      setConfirming(false);
    }
  }

  return (
    <div
      className={`border-b border-white/5 px-4 py-3 transition ${previewing ? "bg-[#56ccf2]/[0.07]" : ""}`}
      style={previewing ? { boxShadow: "inset 3px 0 0 #56ccf2" } : undefined}
    >
      <div className="flex items-start gap-2">
        <span className="mt-px shrink-0 font-mono text-xs font-semibold text-white/40">{circled(option.rank)}</span>
        <ul className="min-w-0 flex-1">
          {option.actions.map((a, i) => (
            <li key={`${a.type}-${a.target}-${i}`} className="text-[13px] leading-snug text-white/90">
              {a.label}
            </li>
          ))}
        </ul>
      </div>

      <div className="mt-2 grid grid-cols-3 gap-1.5 pl-6">
        <Delta label="peak P" value={pct(option.delta.peak_pressure_pct)} good={option.delta.peak_pressure_pct < 0} />
        <Delta label="lead time" value={minutes(option.delta.ttc_gained_min)} good={option.delta.ttc_gained_min > 0} />
        <Delta label="exposed" value={people(option.delta.exposed)} good={option.delta.exposed < 0} />
      </div>

      <p className="mt-2 pl-6 text-[11px] leading-snug text-white/40">{option.rationale}</p>

      <div className="mt-2.5 flex items-center gap-1.5 pl-6">
        <button
          onClick={onPreview}
          className={`rounded border px-2 py-1 text-[11px] transition ${
            previewing
              ? "border-[#56ccf2]/60 bg-[#56ccf2]/15 text-[#56ccf2]"
              : "border-white/15 text-white/60 hover:bg-white/5 hover:text-white/90"
          }`}
        >
          {previewing ? "▪ Previewing" : "▶ Preview"}
        </button>
        <button
          onClick={approve}
          disabled={busy}
          className={`rounded px-2 py-1 text-[11px] font-medium transition disabled:opacity-50 ${
            confirming
              ? "bg-[#eb5757] text-white hover:bg-[#eb5757]/85"
              : "bg-[#3ddc84]/15 text-[#3ddc84] hover:bg-[#3ddc84]/25"
          }`}
        >
          {busy ? "Executing…" : confirming ? "Confirm — dispatches marshals" : "✓ Approve"}
        </button>
        {confirming && !busy && (
          <button onClick={() => setConfirming(false)} className="text-[11px] text-white/40 hover:text-white/70">
            cancel
          </button>
        )}
        <button
          onClick={onDismiss}
          className="ml-auto rounded px-1.5 py-1 text-[11px] text-white/30 transition hover:bg-white/5 hover:text-white/60"
        >
          ✕
        </button>
      </div>
    </div>
  );
}

/** What was approved, and how the promise is holding up. PRD §7.4's closing
 * beat lives on the chart; this is its one-line summary. */
function AppliedRow({ intervention }: { intervention: AppliedIntervention }) {
  const promised = intervention.predicted.peak_crs_zone;
  const delivered = intervention.actual_peak_crs;
  const settled = intervention.actual.length > 0;
  return (
    <div className="border-b border-white/5 bg-[#3ddc84]/[0.05] px-4 py-2.5" style={{ boxShadow: "inset 3px 0 0 #3ddc84" }}>
      <div className="flex items-center gap-2">
        <span className="font-mono text-[10px] uppercase tracking-wide text-[#3ddc84]">executed</span>
        <span className="font-mono text-[10px] text-white/30">
          t+{intervention.approved_at_sim_min.toFixed(1)} min · {intervention.approved_by}
        </span>
      </div>
      <ul className="mt-1">
        {intervention.actions.map((a, i) => (
          <li key={i} className="text-[13px] leading-snug text-white/80">
            {a.label}
          </li>
        ))}
      </ul>
      <div className="mt-1.5 flex items-center gap-3 font-mono text-[10px] text-white/40">
        <span>
          promised peak CRS <span className="text-white/70">{Math.round(promised)}</span>
        </span>
        {settled && (
          <span>
            actual{" "}
            <span style={{ color: LEVEL_COLOR[delivered > promised + 15 ? "amber" : "green"] }}>
              {Math.round(delivered)}
            </span>
          </span>
        )}
        <span className="text-white/25">
          {intervention.task_ids.length} task{intervention.task_ids.length === 1 ? "" : "s"}
          {intervention.broadcast_id ? " · broadcast sent" : ""}
        </span>
      </div>
    </div>
  );
}

function Delta({ label, value, good }: { label: string; value: string; good: boolean }) {
  return (
    <div className="rounded border border-white/10 bg-white/[0.02] px-1.5 py-1">
      <div className="text-[9px] uppercase tracking-wide text-white/35">{label}</div>
      <div className="font-mono text-xs tabular-nums" style={{ color: good ? "#3ddc84" : "#ffffff66" }}>
        {value}
      </div>
    </div>
  );
}

const CIRCLED = ["①", "②", "③", "④", "⑤"];
function circled(rank: number): string {
  return CIRCLED[rank - 1] ?? `${rank}.`;
}

function pct(v: number): string {
  return Math.abs(v) < 0.5 ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(0)}%`;
}

function minutes(v: number): string {
  return Math.abs(v) < 0.1 ? "—" : `${v > 0 ? "+" : ""}${v.toFixed(1)} min`;
}

function people(v: number): string {
  return Math.abs(v) < 1 ? "—" : `${v > 0 ? "+" : "−"}${Math.abs(Math.round(v)).toLocaleString()}`;
}

export type { Recommendation };
