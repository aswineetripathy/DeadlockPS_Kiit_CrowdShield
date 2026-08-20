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
import { useLiveStream } from "./hooks/useLiveStream";
import { api } from "./lib/api";
import type { TwinVenue } from "./types";

export default function App() {
  const [twin, setTwin] = useState<TwinVenue | null>(null);
  const [twinError, setTwinError] = useState<string | null>(null);
  const [view, setView] = useState<View>("command");
  const [selectedZoneId, setSelectedZoneId] = useState<string | null>(null);
  const { zones, alerts, recommendations, actionSeq, feed, sim, status } = useLiveStream();

  useEffect(() => {
    api.getTwin().then(setTwin).catch((e) => setTwinError(String(e)));
  }, []);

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

      {view === "command" && (
        <CommandView
          twin={twin}
          zones={zones}
          feed={feed}
          recommendations={recommendations}
          actionSeq={actionSeq}
          simTMin={sim?.t_min ?? null}
          selectedZoneId={selectedZoneId}
          onSelectZone={setSelectedZoneId}
        />
      )}
      {view === "analytics" && <AnalyticsView twin={twin} zones={zones} />}
      {view === "incidents" && <IncidentsView twin={twin} onSelectZone={selectZone} />}
      {view === "reports" && <ReportsView />}
      {view === "audit" && <AuditView />}
      {view === "privacy" && <PrivacyView />}

      <TransportBar sim={sim} />
    </div>
  );
}
