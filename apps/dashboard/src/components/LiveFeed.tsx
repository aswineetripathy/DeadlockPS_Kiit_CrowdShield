import { useEffect, useState } from "react";
import type { FeedEntry } from "../hooks/useLiveStream";
import { api } from "../lib/api";
import type { Incident } from "../types";

const POLL_MS = 5000;

interface Row {
  id: string;
  ts: string;
  text: string;
  tone: "alert" | "clear" | "incident";
  onClick?: () => void;
}

/** PRD §9.1 task 4.6 — a unified stream of what's happened. Sensor-level
 * events (a specific mesh/vision reading crossing a threshold) aren't a
 * discrete record anywhere in the system — ZoneState is continuous per-tick
 * state, not an event log — so this merges the two feeds that genuinely are
 * discrete events: the alert lifecycle (WS, real-time) and citizen/marshal
 * incident reports (REST-polled, since they have no WS push yet — see
 * app/schemas.py's note on why). Actions and broadcasts join this once
 * Phases 5-6 exist. */
export function LiveFeed({ feed, onSelectZone }: { feed: FeedEntry[]; onSelectZone: (zoneId: string) => void }) {
  const [incidents, setIncidents] = useState<Incident[]>([]);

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
  }, []);

  const rows: Row[] = [
    ...feed.map((f) => ({
      id: f.id,
      ts: f.ts,
      text: f.text,
      tone: (f.kind === "alert_opened" ? "alert" : "clear") as Row["tone"],
      onClick: () => onSelectZone(f.zoneId),
    })),
    ...incidents.map((i) => ({
      id: i.id,
      ts: i.reported_at,
      text: `${i.reported_by_role === "marshal" ? "Marshal" : "Citizen"} report · ${i.category.replace("_", " ")} · ${i.zone_id}`,
      tone: "incident" as const,
      onClick: () => onSelectZone(i.zone_id),
    })),
  ].sort((a, b) => new Date(b.ts).getTime() - new Date(a.ts).getTime());

  return (
    <div className="flex items-center gap-2 overflow-x-auto border-t border-white/10 bg-[#0e141b] px-4 py-1.5 text-xs">
      <span className="shrink-0 font-medium uppercase tracking-wide text-white/30">Live feed</span>
      {rows.length === 0 ? (
        <span className="text-white/25">nothing yet</span>
      ) : (
        rows.slice(0, 40).map((row, i) => (
          <span key={row.id} className="flex shrink-0 items-center gap-2 whitespace-nowrap">
            {i > 0 && <span className="text-white/15">·</span>}
            <button
              onClick={row.onClick}
              className={`font-mono hover:underline ${
                row.tone === "alert" ? "text-[#eb5757]" : row.tone === "incident" ? "text-[#f2c94c]" : "text-white/50"
              }`}
            >
              {fmtClock(row.ts)} {row.text}
            </button>
          </span>
        ))
      )}
    </div>
  );
}

function fmtClock(iso: string): string {
  const d = new Date(iso);
  return d.toLocaleTimeString(undefined, { hour: "2-digit", minute: "2-digit" });
}
