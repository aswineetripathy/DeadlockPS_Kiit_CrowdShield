import { useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { renderMarkdown } from "../lib/markdown";
import type { AfterActionReport, AIStatus, Alert } from "../types";

/** PRD §9.2's Reports view, and §8.4's after-action report.
 *
 * The artefact a district administration is actually left with: what
 * happened, what the sensors saw, what was decided, and — the part no other
 * system in this space can write — whether the predictions were right,
 * computed from the predicted-versus-actual curve every approved intervention
 * already carries.
 *
 * Streamed, because it is long, and because a page that fills in while you
 * read it is a better answer to "is this thing working" than a spinner. The
 * subject is either one alert (an incident: one zone's escalation, with a
 * beginning, a set of drivers, decisions and an end) or the whole event. */
export function ReportsView({ status }: { status: AIStatus | null }) {
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [stored, setStored] = useState<AfterActionReport[]>([]);
  const [subject, setSubject] = useState("event");
  const [markdown, setMarkdown] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    Promise.all([api.getAlerts(false).catch(() => []), api.getReports().catch(() => [])]).then(([a, r]) => {
      setAlerts(a);
      setStored(r);
    });
  }, []);

  useEffect(() => () => abortRef.current?.abort(), []);

  useEffect(() => {
    if (busy) bottomRef.current?.scrollIntoView({ block: "end" });
  }, [markdown, busy]);

  async function generate() {
    abortRef.current?.abort();
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    setError(null);
    setMarkdown("");
    try {
      const response = await api.afterActionReport(subject, controller.signal);
      if (!response.ok) throw new Error(`${response.status} ${await response.text()}`);
      const reader = response.body!.getReader();
      const decoder = new TextDecoder();
      let text = "";
      for (;;) {
        const { done, value } = await reader.read();
        if (done) break;
        text += decoder.decode(value, { stream: true });
        setMarkdown(text);
      }
      api.getReports().then(setStored).catch(() => {});
    } catch (e) {
      if (!controller.signal.aborted) setError(String(e));
    } finally {
      setBusy(false);
      abortRef.current = null;
    }
  }

  const unavailable = status !== null && !status.available;
  const closed = alerts.filter((a) => a.closed_at !== null);

  return (
    <div className="mx-auto max-w-4xl p-6">
      <h1 className="mb-1 text-lg font-semibold text-white/90">Reports</h1>
      <p className="mb-6 text-sm text-white/50">
        After-action reports, generated from the record: the alert timeline, what each sensing lane saw, every approved
        intervention, and how its prediction held up.
      </p>

      {unavailable ? (
        <div className="rounded border border-[#f2c94c]/30 bg-[#f2c94c]/5 px-4 py-3 text-[13px] leading-snug text-[#f2c94c]">
          Report generation needs the AI layer, which is not configured on this server. {status?.reason}.
          <div className="mt-1 text-white/40">
            Everything the report would be written from — alerts, interventions with predicted-versus-actual outcomes,
            incidents, the hash-chained ledger — is already recorded and readable through the Audit and Command views.
          </div>
        </div>
      ) : (
        <>
          <div className="mb-5 flex flex-wrap items-end gap-3 rounded border border-white/10 p-4">
            <label className="flex min-w-[18rem] flex-col gap-1 text-[10px] uppercase tracking-wide text-white/40">
              Subject
              <select
                value={subject}
                onChange={(e) => setSubject(e.target.value)}
                className="rounded border border-white/15 bg-[#0b1016] px-2 py-1.5 text-sm normal-case tracking-normal text-white/90"
              >
                <option value="event">The whole event</option>
                {closed.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.zone_id} · {a.level} · CRS {Math.round(a.crs)} · opened t+{(a.opened_at_sim_min ?? 0).toFixed(1)} min
                  </option>
                ))}
              </select>
            </label>
            <button
              onClick={generate}
              disabled={busy}
              className="rounded bg-[#56ccf2]/15 px-3 py-1.5 text-sm font-medium text-[#56ccf2] transition hover:bg-[#56ccf2]/25 disabled:opacity-40"
            >
              {busy ? "Writing…" : "Generate report"}
            </button>
            {busy && (
              <button
                onClick={() => abortRef.current?.abort()}
                className="text-xs text-white/40 transition hover:text-white/70"
              >
                stop
              </button>
            )}
            {stored.length > 0 && (
              <span className="ml-auto font-mono text-[10px] text-white/25">
                {stored.length} report{stored.length === 1 ? "" : "s"} generated this run
              </span>
            )}
          </div>

          {error && <p className="mb-4 text-[13px] text-[#eb5757]">{error}</p>}

          {markdown ? (
            <article className="rounded border border-white/10 p-5">
              {renderMarkdown(markdown)}
              <div ref={bottomRef} />
              {busy && <span className="inline-block h-3.5 w-1.5 animate-pulse bg-white/50 align-middle" />}
            </article>
          ) : (
            !busy && (
              <div className="rounded border border-dashed border-white/15 p-8 text-center text-sm text-white/30">
                Pick a subject and generate. A report about a closed incident reads best after the scenario has run past
                it — the predicted-versus-actual section needs the observed curve to exist.
              </div>
            )
          )}
        </>
      )}
    </div>
  );
}
