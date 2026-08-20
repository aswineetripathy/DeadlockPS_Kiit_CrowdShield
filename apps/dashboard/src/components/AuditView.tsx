import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { AuditEntry } from "../types";

const POLL_MS = 4000;

/** PRD §9.2's Audit view — the hash-chained ledger (app/ledger.py, §11.5):
 * every alert open/close, and every operator acknowledgement. Recommendation
 * approvals and broadcasts join once Phases 5-6 write to it. The `verify`
 * badge calls the same chain-walk the ledger itself would use to detect
 * tampering — not a static "trust us" claim. */
export function AuditView() {
  const [entries, setEntries] = useState<AuditEntry[]>([]);
  const [verify, setVerify] = useState<{ intact: boolean; entries: number } | null>(null);

  useEffect(() => {
    let cancelled = false;
    function poll() {
      Promise.all([api.getAudit(), api.verifyAudit()]).then(([e, v]) => {
        if (cancelled) return;
        setEntries(e);
        setVerify(v);
      });
    }
    poll();
    const id = setInterval(poll, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  return (
    <div className="mx-auto max-w-4xl overflow-y-auto p-6">
      <div className="mb-4 flex items-center justify-between">
        <div>
          <h1 className="mb-1 text-lg font-semibold text-white/90">Audit</h1>
          <p className="text-sm text-white/50">Every automated alert and operator action, hash-chained and tamper-evident.</p>
        </div>
        {verify && (
          <span
            className={`rounded px-2.5 py-1 font-mono text-xs font-semibold ${
              verify.intact ? "bg-[#3ddc84]/15 text-[#3ddc84]" : "bg-[#eb5757]/15 text-[#eb5757]"
            }`}
          >
            {verify.intact ? "✓ chain intact" : "✕ chain broken"} · {verify.entries} entries
          </span>
        )}
      </div>

      {entries.length === 0 ? (
        <div className="rounded border border-white/10 p-6 text-center text-sm text-white/30">No ledger entries yet</div>
      ) : (
        <div className="overflow-hidden rounded border border-white/10">
          <table className="w-full text-left text-xs">
            <thead className="bg-white/5 text-white/40">
              <tr>
                <th className="px-3 py-2 font-medium">Seq</th>
                <th className="px-3 py-2 font-medium">Time</th>
                <th className="px-3 py-2 font-medium">Actor</th>
                <th className="px-3 py-2 font-medium">Event</th>
                <th className="px-3 py-2 font-medium">Zone</th>
                <th className="px-3 py-2 font-medium">Hash</th>
              </tr>
            </thead>
            <tbody>
              {[...entries].reverse().map((e) => (
                <tr key={e.seq} className="border-t border-white/5 text-white/70">
                  <td className="px-3 py-1.5 font-mono">{e.seq}</td>
                  <td className="px-3 py-1.5 font-mono text-white/50">{new Date(e.ts).toLocaleTimeString()}</td>
                  <td className="px-3 py-1.5">{e.actor}</td>
                  <td className="px-3 py-1.5 font-mono">{e.event_type}</td>
                  <td className="px-3 py-1.5 font-mono">{String(e.payload.zone_id ?? "—")}</td>
                  <td className="px-3 py-1.5 font-mono text-white/30" title={e.hash}>
                    {e.hash.slice(0, 10)}…
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
