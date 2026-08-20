import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { Incident, IncidentStatus, TwinVenue } from "../types";

const POLL_MS = 4000;

const STATUS_LABEL: Record<IncidentStatus, string> = { new: "New", acknowledged: "Acknowledged", resolved: "Resolved" };
const STATUS_COLOR: Record<IncidentStatus, string> = { new: "#eb5757", acknowledged: "#f2c94c", resolved: "#3ddc84" };
const CATEGORY_LABEL: Record<string, string> = {
  crowd_surge: "Crowd surge",
  medical: "Medical",
  barricade: "Barricade",
  lost_person: "Lost person",
  other: "Other",
};

/** PRD §9.2's Incidents view: citizen and marshal reports with a status
 * workflow. "AI-clustered" is Phase 6 (PRD §8.3) — each report here is its
 * own row, not yet deduplicated into a corroboration count; see
 * app/incidents.py's docstring for why that's an honest subset, not a fake
 * version, of the eventual behaviour. */
export function IncidentsView({
  twin,
  incidentSeq,
  onSelectZone,
}: {
  twin: TwinVenue;
  incidentSeq: number;
  onSelectZone: (zoneId: string) => void;
}) {
  const [incidents, setIncidents] = useState<Incident[]>([]);
  const [updating, setUpdating] = useState<string | null>(null);
  const names = Object.fromEntries(twin.zones.map((z) => [z.id, z.name]));

  useEffect(() => {
    let cancelled = false;
    function poll() {
      api
        .getIncidents()
        .then((list) => !cancelled && setIncidents(list))
        .catch(() => {});
    }
    poll();
    const id = setInterval(poll, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
    // `incidentSeq` ticks on the WS push, so a report filed from a phone
    // appears here immediately rather than on the next poll.
  }, [incidentSeq]);

  async function setStatus(id: string, status: IncidentStatus) {
    setUpdating(id);
    try {
      const updated = await api.setIncidentStatus(id, status);
      setIncidents((prev) => prev.map((i) => (i.id === id ? updated : i)));
    } finally {
      setUpdating(null);
    }
  }

  return (
    <div className="mx-auto max-w-3xl overflow-y-auto p-6">
      <h1 className="mb-1 text-lg font-semibold text-white/90">Incidents</h1>
      <p className="mb-6 text-sm text-white/50">
        Citizen and marshal reports, newest first. Reports of the same thing in the same zone collapse into one
        incident — the count is the corroboration, and it is a signal in its own right.
      </p>

      {incidents.length === 0 && <div className="rounded border border-white/10 p-6 text-center text-sm text-white/30">No reports yet</div>}

      <ul className="flex flex-col gap-2">
        {incidents.map((incident) => (
          <li key={incident.id} className="rounded border border-white/10 p-3">
            <div className="flex items-start justify-between gap-3">
              <div className="min-w-0">
                <div className="flex items-center gap-2">
                  <span
                    className="rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase"
                    style={{ background: `${STATUS_COLOR[incident.status]}22`, color: STATUS_COLOR[incident.status] }}
                  >
                    {STATUS_LABEL[incident.status]}
                  </span>
                  <span className="text-sm font-medium text-white/90">{CATEGORY_LABEL[incident.category] ?? incident.category}</span>
                  {incident.corroboration_count > 1 && (
                    // PRD §8.3's whole point: an operator staring at twelve
                    // identical rows learns less than one row that says twelve
                    // people are reporting it. Collapsing without showing the
                    // count would throw away the signal it collapsed for.
                    <span
                      className="rounded bg-[#f2994a]/20 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#f2994a]"
                      title="Independent reports of the same thing in the same zone"
                    >
                      ×{incident.corroboration_count} reporting
                    </span>
                  )}
                  <button onClick={() => onSelectZone(incident.zone_id)} className="font-mono text-xs text-white/40 hover:text-white/70 hover:underline">
                    {incident.zone_id} · {names[incident.zone_id] ?? ""}
                  </button>
                </div>
                {(incident.summary || incident.raw_text) && (
                  <p className="mt-1 text-xs text-white/60">{incident.summary || incident.raw_text}</p>
                )}
                <div className="mt-1 flex flex-wrap items-center gap-x-2 text-[11px] text-white/30">
                  <span>
                    {incident.reported_by_role === "marshal" ? "Marshal" : "Citizen"} report ·{" "}
                    {new Date(incident.reported_at).toLocaleTimeString()}
                  </span>
                  {incident.normalised_by && (
                    // "AI-clustered" and "grouped by zone and dropdown" are
                    // different claims, and a demo should not let a viewer
                    // guess which one produced the row they are looking at.
                    <span
                      className="font-mono"
                      title={
                        incident.normalised_by === "ai"
                          ? "Claude read the report text and produced the key these were grouped by"
                          : "Grouped by zone and the category the reporter selected — no AI layer configured"
                      }
                      style={{ color: incident.normalised_by === "ai" ? "#bb6bd9" : "#ffffff40" }}
                    >
                      · {incident.normalised_by === "ai" ? "AI-clustered" : "clustered by zone + category"}
                    </span>
                  )}
                  {incident.entities.length > 0 && <span>· {incident.entities.join(", ")}</span>}
                </div>
              </div>
              <div className="flex shrink-0 gap-1">
                {incident.status !== "acknowledged" && incident.status !== "resolved" && (
                  <button
                    onClick={() => setStatus(incident.id, "acknowledged")}
                    disabled={updating === incident.id}
                    className="rounded border border-white/15 px-2 py-1 text-[11px] text-white/70 hover:border-white/30 hover:text-white disabled:opacity-50"
                  >
                    Acknowledge
                  </button>
                )}
                {incident.status !== "resolved" && (
                  <button
                    onClick={() => setStatus(incident.id, "resolved")}
                    disabled={updating === incident.id}
                    className="rounded border border-white/15 px-2 py-1 text-[11px] text-white/70 hover:border-white/30 hover:text-white disabled:opacity-50"
                  >
                    Resolve
                  </button>
                )}
              </div>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}
