import type { RiskLevel, ZoneState } from "./types";

// The zone's level exactly as the server's risk engine scored it, never
// re-derived on the phone — see apps/dashboard/src/lib/risk.ts. There is one
// risk model in this system and it is the calibrated one.
export function levelOf(state: ZoneState | null | undefined): RiskLevel {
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
