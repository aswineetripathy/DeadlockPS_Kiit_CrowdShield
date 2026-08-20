import { useCallback, useEffect, useState } from "react";
import { BroadcastComposer } from "./BroadcastComposer";
import { CopilotPanel } from "./CopilotPanel";
import { LiveFeed } from "./LiveFeed";
import { MapLayerToggle } from "./MapLayerToggle";
import { DEFAULT_MAP_LAYERS, MapView } from "./MapView";
import { RecommendationCards } from "./RecommendationCards";
import { RiskBoard } from "./RiskBoard";
import { ZoneDrillDown, type CurveOverlay } from "./ZoneDrillDown";
import type { FeedEntry } from "../hooks/useLiveStream";
import { api } from "../lib/api";
import type {
  AIStatus,
  AppliedIntervention,
  CopilotProposal,
  Recommendation,
  RecommendationSet,
  TwinVenue,
  ZoneState,
} from "../types";

// PRD §2.3 puts production auth and RBAC out of scope; the demo runs as one
// seeded control-room operator. The identity still travels with every
// approval into the audit ledger, so replacing this constant with a real
// login is the whole of that change.
const OPERATOR = "operator:control-room";

const APPLIED_POLL_MS = 4000;

interface Props {
  twin: TwinVenue;
  zones: Record<string, ZoneState>;
  aiStatus: AIStatus | null;
  feed: FeedEntry[];
  incidentSeq: number;
  recommendations: Record<string, RecommendationSet>;
  actionSeq: number;
  simTMin: number | null;
  selectedZoneId: string | null;
  onSelectZone: (zoneId: string) => void;
}

/** PRD §9.1's Command layout — "the only screen an operator needs during an
 * event": live map (with the layer toggle), the risk board ranked by CRS,
 * the ranked interventions for the selected zone, the drill-down, and the
 * live feed strip. The copilot panel from the mockup is Phase 6 — not
 * stubbed here ahead of the engine that produces it, same principle as
 * app/schemas.py's note on WS message types. */
export function CommandView({
  twin,
  zones,
  aiStatus,
  feed,
  incidentSeq,
  recommendations,
  actionSeq,
  simTMin,
  selectedZoneId,
  onSelectZone,
}: Props) {
  const [hoveredZoneId, setHoveredZoneId] = useState<string | null>(null);
  const [layers, setLayers] = useState(DEFAULT_MAP_LAYERS);
  const [preview, setPreview] = useState<{ zoneId: string; option: Recommendation; anchorMin: number } | null>(null);
  const [applied, setApplied] = useState<AppliedIntervention[]>([]);
  const [sweeping, setSweeping] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [manualSets, setManualSets] = useState<Record<string, RecommendationSet>>({});
  // The composer takes over the drill-down pane rather than opening over the
  // map: eight languages across three channels needs the room, and PRD §9.3
  // principle 5 is that nothing modal covers a live venue.
  const [composing, setComposing] = useState<string | null>(null);

  // Applied interventions are polled rather than pushed: the record's
  // observed curve accrues over the fifteen minutes *after* approval, so the
  // `action` message that announced it carried an empty one.
  useEffect(() => {
    let cancelled = false;
    function poll() {
      api
        .getInterventions()
        .then((list) => !cancelled && setApplied(list))
        .catch(() => {});
    }
    poll();
    const id = setInterval(poll, APPLIED_POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, [actionSeq]);

  // The server pushes a set when an alert opens and after every approval;
  // anything else the operator asks for lands in `manualSets`.
  const set = selectedZoneId ? (recommendations[selectedZoneId] ?? manualSets[selectedZoneId] ?? null) : null;

  const runSweep = useCallback(async () => {
    if (!selectedZoneId) return;
    setSweeping(true);
    setError(null);
    try {
      const result = await api.recommend(selectedZoneId);
      setManualSets((prev) => ({ ...prev, [selectedZoneId]: result }));
    } catch (e) {
      setError(String(e));
    } finally {
      setSweeping(false);
    }
  }, [selectedZoneId]);

  async function approve(option: Recommendation) {
    if (!selectedZoneId) return;
    setError(null);
    try {
      await api.applyIntervention({
        zone_id: selectedZoneId,
        recommendation_id: option.id,
        approved_by: OPERATOR,
      });
      setPreview(null);
    } catch (e) {
      setError(String(e));
    }
  }

  // Preview beats promise: while an operator is comparing an option, that is
  // the curve they asked to see. Otherwise the chart carries what the last
  // approved intervention promised, so the actual line can be watched
  // against it (PRD §7.4).
  const appliedHere = applied.filter((iv) => iv.zone_id === selectedZoneId);
  const latest = appliedHere[appliedHere.length - 1];
  const overlay: CurveOverlay | null =
    preview && preview.zoneId === selectedZoneId
      ? { kind: "preview", anchorSimMin: preview.anchorMin, points: preview.option.projected.trajectory }
      : latest
        ? { kind: "promised", anchorSimMin: latest.approved_at_sim_min, points: latest.predicted.trajectory }
        : null;

  const selectedZoneName = selectedZoneId ? (twin.zones.find((z) => z.id === selectedZoneId)?.name ?? selectedZoneId) : "";

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex min-h-0 flex-1">
        <main className="flex min-w-0 flex-[3] flex-col">
          <div className="relative min-h-0 flex-[3]">
            <MapView twin={twin} zones={zones} onHoverZone={setHoveredZoneId} layers={layers} />
            <MapLayerToggle layers={layers} onChange={setLayers} />
          </div>
          <div className="h-72 shrink-0 border-t border-white/10 bg-[#0e141b]">
            {composing ? (
              <BroadcastComposer
                twin={twin}
                status={aiStatus}
                zoneId={composing}
                operator={OPERATOR}
                onClose={() => setComposing(null)}
                onSent={() => setError(null)}
              />
            ) : (
              <ZoneDrillDown twin={twin} zoneId={selectedZoneId} zones={zones} overlay={overlay} simTMin={simTMin} />
            )}
          </div>
        </main>
        <aside className="flex w-96 shrink-0 flex-col border-l border-white/10 bg-[#0e141b]">
          <div className="min-h-0 flex-1 overflow-hidden">
            <RiskBoard
              twin={twin}
              zones={zones}
              selectedZoneId={selectedZoneId}
              hoveredZoneId={hoveredZoneId}
              onSelectZone={onSelectZone}
            />
          </div>
          {error && <div className="border-t border-white/10 px-4 py-2 text-[11px] text-[#eb5757]">{error}</div>}
          <RecommendationCards
            set={set}
            loading={sweeping}
            zoneName={selectedZoneName}
            applied={appliedHere}
            previewId={preview?.zoneId === selectedZoneId ? preview.option.id : null}
            onPreview={(option) =>
              setPreview(
                option && selectedZoneId && set
                  ? { zoneId: selectedZoneId, option, anchorMin: set.sim_t_min }
                  : null,
              )
            }
            onApprove={approve}
            onDismiss={() => {}}
            onRefresh={runSweep}
            onAnnounce={selectedZoneId ? () => setComposing(selectedZoneId) : undefined}
          />
          <CopilotPanel
            status={aiStatus}
            selectedZoneId={selectedZoneId}
            operator={OPERATOR}
            onApproved={(proposal: CopilotProposal) => {
              // A broadcast proposal approves into a *draft*; PRD §8.2 puts
              // an operator between generation and the crowd, so the composer
              // opens rather than anything being sent.
              if (proposal.kind === "broadcast") setComposing(proposal.zone_id);
            }}
          />
        </aside>
      </div>
      <LiveFeed feed={feed} incidentSeq={incidentSeq} onSelectZone={onSelectZone} />
    </div>
  );
}
