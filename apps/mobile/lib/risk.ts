import type { RiskLevel } from "./types";

// The zone's level is taken exactly as the server's risk engine scored it and
// is never re-derived on the phone — see apps/dashboard/src/lib/risk.ts. There
// is one risk model in this system and it is the calibrated one; this file is
// only how that level is drawn.
//
// The *words* for each level live in lib/i18n.ts (`level.green` and friends),
// because they are shown to a visitor and the app speaks eight languages.
export const LEVEL_COLOR: Record<RiskLevel, string> = {
  green: "#3ddc84",
  amber: "#f2c94c",
  orange: "#f2994a",
  red: "#eb5757",
  critical: "#c81e3a",
};
