import type { RiskLevel } from "../types";

// Density bands from PRD §6.4 (Fruin LOS). Phase 2's risk engine hasn't
// landed yet, so ZoneState.level/crs stay at their schema defaults — this
// derives a level from density alone as an honest Phase-1 stand-in using
// the *same* thresholds the real CRS-based levels will use, so the map
// already reads correctly and won't need a rewrite when Phase 2 lands.
export function levelForDensity(density: number): RiskLevel {
  if (density >= 6) return "critical";
  if (density >= 5) return "red";
  if (density >= 4) return "orange";
  if (density >= 2) return "amber";
  return "green";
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
