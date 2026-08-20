import { useEffect, useState } from "react";
import { AlertCards } from "./components/AlertCards";
import { AnalyticsView } from "./components/AnalyticsView";
import { AuditView } from "./components/AuditView";
import { CommandView } from "./components/CommandView";
import { IncidentsView } from "./components/IncidentsView";
import { NavTabs, type View } from "./components/NavTabs";
import { PrivacyView } from "./components/PrivacyView";
import { ReportsView } from "./components/ReportsView";
import { TransportBar } from "./components/TransportBar";
import { TwinView } from "./components/TwinView";
import { useLiveStream } from "./hooks/useLiveStream";
import { api } from "./lib/api";
import type { AIStatus, TwinVenue } from "./types";

function fmtClock(tMin: number): string {
  const m = Math.floor(tMin);
  return `${String(m).padStart(2, "0")}:${String(Math.round((tMin - m) * 60)).padStart(2, "0")}`;
}

export default function App() {
  const [twin, setTwin] = useState<TwinVenue | null>(null);
  const [twinError, setTwinError] = useState<string | null>(null);
  const [view, setView] = useState<View>("command");
  const [selectedZoneId, setSelectedZoneId] = useState<string | null>(null);
  // Non-null while a seek is in flight. A deep multi-modal seek replays every
  // tick through the full pipeline and can take the better part of a minute
  // (docs/RISK_MODEL.md §11.4); until it lands, every number on screen is
  // from before it, and saying so is better than looking broken.
  const [seekingTo, setSeekingTo] = useState<number | null>(null);
  // Whether the AI layer is configured. Fetched once: it is a property of the
  // server's deployment, not of the scenario, and every panel that depends on
  // it would rather say so plainly than discover it from a failed request.
  const [aiStatus, setAIStatus] = useState<AIStatus | null>(null);
  const { zones, alerts, recommendations, actionSeq, incidentSeq, feed, sim, status } = useLiveStream();

  useEffect(() => {
    api.getTwin().then(setTwin).catch((e) => setTwinError(String(e)));
    api.getAIStatus().then(setAIStatus).catch(() => {});
  }, []);

  // PRD §9.3 principle 1 — "one number, one action". An operator arriving at
  // a live alert should not have to work out which zone the system is
  // shouting about before the drill-down and its ranked interventions will
  // show them anything. `alerts` is CRS-ordered, so this focuses the worst
  // one, and only ever while nothing has been chosen: a deliberate selection
  // is never overridden.
  useEffect(() => {
    setSelectedZoneId((current) => current ?? alerts[0]?.zone_id ?? null);
  }, [alerts]);

  // Cross-view zone linkage (PRD §9.2's Incidents "map linkage", and every
  // alert/feed row): selecting a zone anywhere always jumps to Command,
  // where the drill-down and map actually live.
  function selectZone(zoneId: string) {
    setSelectedZoneId(zoneId);
    setView("command");
  }

  const totalOccupancy = Object.values(zones).reduce((s, z) => s + z.occupancy, 0);

  if (twinError) {
    return (
      <div className="flex h-screen items-center justify-center bg-[#0b1016] text-red-400">
        Failed to load venue: {twinError}
      </div>
    );
  }
  if (!twin) {
    return <div className="flex h-screen items-center justify-center bg-[#0b1016] text-white/50">Loading venue…</div>;
  }

  return (
    <div className="flex h-screen flex-col bg-[#0b1016] text-white">
      <header className="flex items-center gap-4 border-b border-white/10 bg-[#0e141b] px-4 py-2.5">
        <div className="flex items-center gap-2">
          <span className="text-[15px] font-semibold tracking-tight">CrowdShield</span>
          <span className="text-white/30">▸</span>
          <span className="text-sm text-white/60">{twin.name}</span>
        </div>
        <div className="ml-auto flex items-center gap-4 text-sm">
          <span
            className={`flex items-center gap-1.5 ${status === "open" ? "text-[#3ddc84]" : "text-white/40"}`}
            title={`Stream: ${status}`}
          >
            <span className={`h-1.5 w-1.5 rounded-full ${status === "open" ? "bg-[#3ddc84]" : "bg-white/30"}`} />
            {status === "open" ? "Live" : status === "connecting" ? "Connecting…" : "Disconnected"}
          </span>
          {aiStatus !== null && !aiStatus.available && (
            <span
              className="rounded bg-[#f2c94c]/15 px-2 py-0.5 font-mono text-[11px] text-[#f2c94c]"
              title={aiStatus.reason ?? undefined}
            >
              AI off
            </span>
          )}
          {aiStatus?.available && (
            <span className="font-mono text-[11px] text-white/30" title={`${aiStatus.provider} · ${aiStatus.model}`}>
              {aiStatus.provider}
            </span>
          )}
          {alerts.length > 0 && (
            <span className="rounded bg-[#eb5757]/20 px-2 py-0.5 font-mono text-[#eb5757]">
              {alerts.length} active alert{alerts.length > 1 ? "s" : ""}
            </span>
          )}
          <span className="font-mono tabular-nums text-white/70">👥 {totalOccupancy.toLocaleString()}</span>
        </div>
      </header>

      <NavTabs view={view} onChange={setView} />
      <AlertCards alerts={alerts} twin={twin} onSelectZone={selectZone} />

      {seekingTo !== null && (
        <div className="flex shrink-0 items-center gap-2 border-b border-white/10 bg-[#f2c94c]/10 px-4 py-1.5 text-[11px] text-[#f2c94c]">
          <span className="h-1.5 w-1.5 animate-pulse rounded-full bg-[#f2c94c]" />
          Replaying to {fmtClock(seekingTo)} — every tick goes back through the full pipeline, so the board below is
          still showing the moment before the seek.
        </div>
      )}

      {view === "command" ? (
        <CommandView
          twin={twin}
          zones={zones}
          aiStatus={aiStatus}
          feed={feed}
          incidentSeq={incidentSeq}
          recommendations={recommendations}
          actionSeq={actionSeq}
          simTMin={sim?.t_min ?? null}
          selectedZoneId={selectedZoneId}
          onSelectZone={setSelectedZoneId}
        />
      ) : (
        // Every other view is a document, not a layout: it gets the column's
        // remaining height and scrolls inside it. Without `flex-1` a short
        // one (Reports, an empty Incidents board) sizes to its content and
        // leaves the transport bar stranded halfway up the screen.
        <div className="min-h-0 flex-1 overflow-y-auto">
          {view === "twin" && <TwinView twin={twin} zones={zones} />}
          {view === "analytics" && <AnalyticsView twin={twin} zones={zones} />}
          {view === "incidents" && (
            <IncidentsView twin={twin} incidentSeq={incidentSeq} onSelectZone={selectZone} />
          )}
          {view === "reports" && <ReportsView status={aiStatus} />}
          {view === "audit" && <AuditView />}
          {view === "privacy" && <PrivacyView />}
        </div>
      )}

      <TransportBar sim={sim} onSeek={setSeekingTo} />
    </div>
  );
}
