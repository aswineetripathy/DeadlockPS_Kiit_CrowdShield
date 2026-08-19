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

export function formatTtc(minutes: number | null | undefined): string {
  if (minutes === null || minutes === undefined) return "—";
  if (minutes < 0.5) return "now";
  return `${minutes.toFixed(minutes < 10 ? 1 : 0)} min`;
}
