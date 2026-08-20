import { useState } from "react";
import { LiveFeed } from "./LiveFeed";
import { MapLayerToggle } from "./MapLayerToggle";
import { DEFAULT_MAP_LAYERS, MapView } from "./MapView";
import { RiskBoard } from "./RiskBoard";
import { ZoneDrillDown } from "./ZoneDrillDown";
import type { FeedEntry } from "../hooks/useLiveStream";
import type { TwinVenue, ZoneState } from "../types";

interface Props {
  twin: TwinVenue;
  zones: Record<string, ZoneState>;
  feed: FeedEntry[];
  selectedZoneId: string | null;
  onSelectZone: (zoneId: string) => void;
}

/** PRD §9.1's Command layout — "the only screen an operator needs during an
 * event": live map (with the layer toggle), the risk board ranked by CRS,
 * the selected zone's drill-down, and the live feed strip. Recommendations
 * and the copilot panel from the mockup are Phase 5/6 — not stubbed here
 * ahead of the engines that produce them, same principle as app/schemas.py's
 * note on WS message types. */
export function CommandView({ twin, zones, feed, selectedZoneId, onSelectZone }: Props) {
  const [hoveredZoneId, setHoveredZoneId] = useState<string | null>(null);
  const [layers, setLayers] = useState(DEFAULT_MAP_LAYERS);

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="flex min-h-0 flex-1">
        <main className="flex min-w-0 flex-[3] flex-col">
          <div className="relative min-h-0 flex-[3]">
            <MapView twin={twin} zones={zones} onHoverZone={setHoveredZoneId} layers={layers} />
            <MapLayerToggle layers={layers} onChange={setLayers} />
          </div>
          <div className="h-72 shrink-0 border-t border-white/10 bg-[#0e141b]">
            <ZoneDrillDown twin={twin} zoneId={selectedZoneId} zones={zones} />
          </div>
        </main>
        <aside className="w-96 shrink-0 border-l border-white/10 bg-[#0e141b]">
          <RiskBoard twin={twin} zones={zones} selectedZoneId={selectedZoneId} hoveredZoneId={hoveredZoneId} onSelectZone={onSelectZone} />
        </aside>
      </div>
      <LiveFeed feed={feed} onSelectZone={onSelectZone} />
    </div>
  );
}
