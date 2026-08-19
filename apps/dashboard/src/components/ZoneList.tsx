import { LEVEL_COLOR, LEVEL_LABEL, levelOf, SOURCE_KIND_COLOR, sourceKind } from "../lib/risk";
import type { TwinVenue, ZoneState } from "../types";

interface Props {
  twin: TwinVenue;
  zones: Record<string, ZoneState>;
  hoveredZoneId: string | null;
}

/** Zones ranked by Crush Risk Score. Phase 4 turns this into the full Risk
 * Board (sparklines, per-zone drill-down); ranking by CRS rather than by
 * headcount is the part that matters now, because "which zone needs me
 * first" is not the same question as "which zone is fullest".
 *
 * Source badges and the confidence indicator are Phase 3's own exit gate
 * (PRD §5.6: "zone_confidence is surfaced on the dashboard per zone" —
 * "displayed uncertainty is a user-friendliness feature, not a weakness"),
 * not deferred to Phase 4: an operator glancing down this list should be
 * able to see *which* zones are corroborated by more than one modality
 * without opening anything. */
function SourceBadges({ state }: { state: ZoneState | undefined }) {
  if (!state || state.sources.length === 0) {
    return <span className="text-[10px] text-white/25">no sources</span>;
  }
  return (
    <div className="flex flex-wrap items-center gap-1">
      {state.sources.map((source) => {
        const kind = sourceKind(source);
        return (
          <span
            key={source}
            className="rounded px-1 py-px font-mono text-[9px] leading-tight"
            style={{ background: `${SOURCE_KIND_COLOR[kind]}22`, color: SOURCE_KIND_COLOR[kind] }}
            title={`modality: ${kind}`}
          >
            {source}
          </span>
        );
      })}
      <span
        className="ml-auto font-mono text-[10px] tabular-nums text-white/40"
        title={state.modalities_agree ? "mesh and vision densities agree" : "single-modality or disagreeing"}
      >
        {Math.round(state.confidence * 100)}%{state.modalities_agree ? " ✓" : ""}
      </span>
    </div>
  );
}
export function ZoneList({ twin, zones, hoveredZoneId }: Props) {
  const rows = twin.zones
    .map((z) => ({ zone: z, state: zones[z.id] }))
    .sort((a, b) => (b.state?.crs ?? 0) - (a.state?.crs ?? 0));

  return (
    <div className="flex h-full flex-col overflow-y-auto">
      <div className="sticky top-0 border-b border-white/10 bg-[#0e141b] px-4 py-2 text-xs font-medium uppercase tracking-wide text-white/40">
        Zones by crush risk
      </div>
      <ul>
        {rows.map(({ zone, state }) => {
          const level = levelOf(state);
          const isHovered = hoveredZoneId === zone.id;
          return (
            <li
              key={zone.id}
              className={`border-b border-white/5 px-4 py-2 transition ${isHovered ? "bg-white/10" : ""}`}
            >
              <div className="flex items-center gap-3">
                <span className="h-2.5 w-2.5 shrink-0 rounded-full" style={{ background: LEVEL_COLOR[level] }} />
                <div className="min-w-0 flex-1">
                  <div className="truncate text-sm text-white/90">{zone.name}</div>
                  <div className="truncate text-[11px] text-white/40">
                    {zone.id} · {LEVEL_LABEL[level]}
                  </div>
                </div>
                <div className="shrink-0 text-right font-mono text-xs tabular-nums">
                  <div style={{ color: LEVEL_COLOR[level] }}>CRS {Math.round(state?.crs ?? 0)}</div>
                  <div className="text-white/40">{(state?.density ?? 0).toFixed(2)} p/m²</div>
                </div>
              </div>
              <div className="mt-1.5 pl-[22px]">
                <SourceBadges state={state} />
              </div>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
