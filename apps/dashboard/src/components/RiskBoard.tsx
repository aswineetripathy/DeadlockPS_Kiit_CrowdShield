import { formatTtc, LEVEL_COLOR, LEVEL_ICON, LEVEL_LABEL, levelOf, SOURCE_KIND_COLOR, sourceKind } from "../lib/risk";
import type { TwinVenue, ZoneState } from "../types";

interface Props {
  twin: TwinVenue;
  zones: Record<string, ZoneState>;
  selectedZoneId: string | null;
  hoveredZoneId: string | null;
  onSelectZone: (zoneId: string) => void;
}

/** PRD §9.1/§9.2's Risk Board: zones ranked by Crush Risk Score, each with a
 * level chip, a TTC countdown, and its corroboration — the panel an operator
 * reads top-to-bottom to answer "which zone needs me first", which is not
 * the same question as "which zone is fullest" (hence the CRS sort, not a
 * headcount one). Clicking a row selects it for the drill-down panel. */
export function RiskBoard({ twin, zones, selectedZoneId, hoveredZoneId, onSelectZone }: Props) {
  const rows = twin.zones
    .map((z) => ({ zone: z, state: zones[z.id] }))
    .sort((a, b) => (b.state?.crs ?? 0) - (a.state?.crs ?? 0));

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <div className="sticky top-0 z-10 border-b border-white/10 bg-[#0e141b] px-4 py-2 text-xs font-medium uppercase tracking-wide text-white/40">
        Risk board
      </div>
      <ul>
        {rows.map(({ zone, state }) => {
          const level = levelOf(state);
          const isSelected = selectedZoneId === zone.id;
          const isHovered = hoveredZoneId === zone.id;
          const ttc = state?.ttc_min;
          const urgent = ttc !== null && ttc !== undefined && ttc <= 10;
          return (
            <li key={zone.id}>
              <button
                onClick={() => onSelectZone(zone.id)}
                className={`flex w-full flex-col gap-1.5 border-b border-white/5 px-4 py-2.5 text-left transition ${
                  isSelected ? "bg-white/10" : isHovered ? "bg-white/5" : ""
                }`}
                style={isSelected ? { boxShadow: `inset 3px 0 0 ${LEVEL_COLOR[level]}` } : undefined}
              >
                <div className="flex items-center gap-3">
                  <span
                    className="shrink-0 rounded px-1.5 py-0.5 font-mono text-[10px] font-semibold uppercase tracking-wide"
                    style={{ background: `${LEVEL_COLOR[level]}22`, color: LEVEL_COLOR[level] }}
                  >
                    <span aria-hidden="true">{LEVEL_ICON[level]}</span> {LEVEL_LABEL[level]}
                  </span>
                  <div className="min-w-0 flex-1">
                    <div className="truncate text-sm text-white/90">{zone.name}</div>
                    <div className="truncate text-[11px] text-white/40">{zone.id}</div>
                  </div>
                  <div className="shrink-0 text-right font-mono text-xs tabular-nums">
                    <div style={{ color: LEVEL_COLOR[level] }}>CRS {Math.round(state?.crs ?? 0)}</div>
                    <div className="text-white/40">{(state?.density ?? 0).toFixed(2)} p/m²</div>
                  </div>
                </div>
                <div className="flex items-center justify-between pl-[62px]">
                  <div className="flex flex-wrap items-center gap-1">
                    {(state?.sources ?? []).map((source) => {
                      const kind = sourceKind(source);
                      return (
                        <span
                          key={source}
                          className="rounded px-1 py-px font-mono text-[9px] leading-tight"
                          style={{ background: `${SOURCE_KIND_COLOR[kind]}22`, color: SOURCE_KIND_COLOR[kind] }}
                        >
                          {source}
                        </span>
                      );
                    })}
                    {(!state || state.sources.length === 0) && (
                      <span className="text-[10px] text-white/25">no sources</span>
                    )}
                  </div>
                  <span
                    className={`shrink-0 font-mono text-[11px] tabular-nums ${urgent ? "font-semibold text-[#eb5757]" : "text-white/40"}`}
                  >
                    {ttc !== null && ttc !== undefined ? `critical in ${formatTtc(ttc)}` : "—"}
                  </span>
                </div>
              </button>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
