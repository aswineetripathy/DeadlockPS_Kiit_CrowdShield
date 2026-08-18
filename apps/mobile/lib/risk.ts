import type { RiskLevel } from "./types";

// Same density bands as apps/dashboard/src/lib/risk.ts — see that file's
// comment for why this is derived from density rather than the not-yet-
// computed CRS (Phase 2 risk engine).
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
