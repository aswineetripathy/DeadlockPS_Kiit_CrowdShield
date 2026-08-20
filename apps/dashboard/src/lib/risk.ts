import type { RiskLevel, ZoneState } from "../types";

/** The zone's level as the risk engine scored it (PRD §6.4). Falls back to
 * green only for zones that have not reported yet — never re-derives a level
 * on the client, so there is exactly one risk model in the system and it is
 * the one that is calibrated, tested and auditable. */
export function levelOf(state: ZoneState | undefined): RiskLevel {
  return state?.level ?? "green";
}

export const LEVEL_COLOR: Record<RiskLevel, string> = {
  green: "#3ddc84",
  amber: "#f2c94c",
  orange: "#f2994a",
  red: "#eb5757",
  critical: "#c81e3a",
};

/** PRD §9.3 principle 2 — "colour is never the only channel. Every risk
 * level carries an icon and a label." Colour-blind accessibility, and it
 * survives a compressed demo video, where a dark amber and a dark orange
 * are the same pixel. Shapes are ordered by how much they interrupt the eye,
 * so the ranking reads without knowing the legend. */
export const LEVEL_ICON: Record<RiskLevel, string> = {
  green: "●",
  amber: "◐",
  orange: "◆",
  red: "▲",
  critical: "✕",
};

export const LEVEL_LABEL: Record<RiskLevel, string> = {
  green: "Free movement",
  amber: "Dense",
  orange: "Restricted",
  red: "Crush risk",
  critical: "Critical",
};

/** Operator-facing names for the CRS factors (PRD §6.3, §7.3). `pressure` is
 * the crowd-turbulence term; the config key stays `pressure` so the
 * calibration file and the API payload share one vocabulary. */
export const DRIVER_LABEL: Record<string, string> = {
  pressure: "turbulence",
  compression: "compression",
  counterflow: "counterflow",
  density: "density",
  rate: "rate of rise",
  jostle: "jostling",
};

/** A zone's `sources` are raw source_ids (PRD §5.1's `source_id`, e.g.
 * "mesh", "sim", "cam-east-corridor") — there's no modality field on
 * ZoneState to key off directly, so this is the same cam-/mesh/sim pattern
 * every source_id in the system actually follows. Used only to pick a badge
 * colour; the label shown to an operator is always the real source_id. */
export function sourceKind(sourceId: string): "vision" | "mesh" | "sim" | "manual" {
  if (sourceId.startsWith("cam-")) return "vision";
  if (sourceId === "mesh") return "mesh";
  if (sourceId === "sim") return "sim";
  return "manual";
}

export const SOURCE_KIND_COLOR: Record<ReturnType<typeof sourceKind>, string> = {
  vision: "#56ccf2",
  mesh: "#bb6bd9",
  sim: "#9aa5b1",
  manual: "#f2c94c",
};

/** Colours for the driver decomposition stacked bar (PRD §6.3, task 4.4) —
 * one per CRS factor, distinct from LEVEL_COLOR since these answer "why",
 * not "how bad". `pressure` (turbulence) gets the boldest colour: it is the
 * dominant weight in the model (w=2.2) and the whole thesis's headline term. */
export const DRIVER_COLOR: Record<string, string> = {
  pressure: "#eb5757",
  compression: "#f2994a",
  counterflow: "#bb6bd9",
  density: "#56ccf2",
  rate: "#f2c94c",
  jostle: "#6fcf97",
};

// config.yaml's risk.rho_crit (PRD Appendix B) — mirrored by hand, like
// apps/mobile/lib/mesh.ts already mirrors the backend's other constants.
// Only used here to pick a reference point for the heat layer's colour
// scale; the risk engine itself is the one and only source of the CRS the
// rest of the UI is built around.
const RHO_CRIT_PM2 = 5.0;
const HEAT_STOPS: [number, [number, number, number]][] = [
  [0, [11, 22, 38]], // near-empty -> the map's own background tone
  [0.4, [56, 204, 242]], // light -> cool blue
  [0.8, [242, 201, 76]], // approaching rho_crit -> amber
  [1.3, [235, 87, 87]], // well past rho_crit -> red
];

/** Map layer toggle's "Heat" mode (PRD §9.1 task 4.2) — density, not risk
 * level. Deliberately a different scale from LEVEL_COLOR: heat answers "how
 * full", risk answers "how dangerous", and the whole point of the pressure
 * model (PRD §6.2) is that those two questions have different answers. */
export function densityColor(density: number): string {
  const t = Math.max(0, density) / RHO_CRIT_PM2;
  let lo = HEAT_STOPS[0];
  let hi = HEAT_STOPS[HEAT_STOPS.length - 1];
  for (let i = 0; i < HEAT_STOPS.length - 1; i++) {
    if (t >= HEAT_STOPS[i][0] && t <= HEAT_STOPS[i + 1][0]) {
      lo = HEAT_STOPS[i];
      hi = HEAT_STOPS[i + 1];
      break;
    }
  }
  const span = hi[0] - lo[0] || 1;
  const f = Math.max(0, Math.min(1, (t - lo[0]) / span));
  const [r, g, b] = lo[1].map((c, i) => Math.round(c + (hi[1][i] - c) * f));
  return `rgb(${r}, ${g}, ${b})`;
}

export function formatTtc(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined) return "—";
  if (minutes < 0.5) return "now";
  return `${minutes.toFixed(minutes < 10 ? 1 : 0)} min`;
}
