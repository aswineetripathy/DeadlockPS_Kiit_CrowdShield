import { LEVEL_COLOR, LEVEL_LABEL, levelForDensity } from "../lib/risk";
import type { TwinVenue, ZoneState } from "../types";

interface Props {
  twin: TwinVenue;
  zones: Record<string, ZoneState>;
  hoveredZoneId: string | null;
}

/** Zones ranked by density — a Phase-1 stand-in for Phase 4's full Risk
 * Board (which ranks by CRS once the risk engine exists). */
export function ZoneList({ twin, zones, hoveredZoneId }: Props) {
  const rows = twin.zones
    .map((z) => ({ zone: z, state: zones[z.id] }))
    .sort((a, b) => (b.state?.density ?? 0) - (a.state?.density ?? 0));

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <div className="sticky top-0 border-b border-white/10 bg-[#0e141b] px-4 py-2 text-xs font-medium uppercase tracking-wide text-white/40">
        Zones by density
      </div>
      <ul>
        {rows.map(({ zone, state }) => {
          const density = state?.density ?? 0;
          const level = levelForDensity(density);
          const isHovered = hoveredZoneId === zone.id;
          return (
            <li
              key={zone.id}
              className={`flex items-center gap-3 border-b border-white/5 px-4 py-2 transition ${
                isHovered ? "bg-white/10" : ""
              }`}
            >
              <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: LEVEL_COLOR[level] }} />
              <div className="min-w-0 flex-1">
                <div className="truncate text-sm text-white/90">{zone.name}</div>
                <div className="truncate text-[11px] text-white/40">
                  {zone.id} · {LEVEL_LABEL[level]}
                </div>
              </div>
              <div className="shrink-0 text-right font-mono text-xs tabular-nums text-white/70">
                <div>{density.toFixed(2)} p/m²</div>
                <div className="text-white/40">{state?.occupancy ?? 0} people</div>
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
