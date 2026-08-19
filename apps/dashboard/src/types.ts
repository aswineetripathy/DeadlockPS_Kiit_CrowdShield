// Mirrors apps/api/app/schemas.py — the frozen contracts. Keep field names
// identical to the backend's JSON output (snake_case) rather than
// re-casing, so there is exactly one schema to keep in sync, not two.

export type RiskLevel = "green" | "amber" | "orange" | "red" | "critical";
export type ZoneType = "corridor" | "plaza" | "queue" | "gate" | "exit" | "facility";
export type EdgeState = "open" | "one_way_fwd" | "one_way_rev" | "closed";
export type GateKind = "entry" | "exit";
export type GateState = "open" | "closed" | "metered";

export interface Zone {
  id: string;
  name: string;
  type: ZoneType;
  area_m2: number;
  nominal_capacity: number;
  polygon: [number, number][]; // [lon, lat] closed ring
  sensors: string[];
}

export interface Edge {
  id: string;
  from: string;
  to: string;
  width_m: number;
  length_m: number;
  bidirectional: boolean;
  specific_flow: number;
  state: EdgeState;
  counterflow_ratio: number;
}

export interface Gate {
  id: string;
  name: string;
  zone_id: string;
  kind: GateKind;
  emergency: boolean;
  state: GateState;
  max_throughput_pps: number;
  metered_rate_pps: number | null;
}

export interface TwinVenue {
  venue_id: string;
  name: string;
  crs: string;
  origin_lon: number;
  origin_lat: number;
  zones: Zone[];
  edges: Edge[];
  gates: Gate[];
}

export interface ZoneState {
  zone_id: string;
  ts: string;
  density: number;
  density_roc: number;
  velocity: [number, number];
  speed_var: number;
  divergence: number;
  counterflow_ratio: number;
  jostle_fraction: number;
  throughflow: number;
  occupancy: number;
  pressure: number;
  crs: number;
  level: RiskLevel;
  ttc_min: number | null;
  crs_forecast: number | null;
  drivers: Record<string, number>;
  confidence: number;
  modalities_agree: boolean;
  sources: string[];
}

export type AlertState = "open" | "acknowledged" | "closed";
export type AlertBasis = "observed" | "forecast";

export interface Alert {
  id: string;
  zone_id: string;
  level: RiskLevel;
  /** The score the gate fired on: max(observed, forecast peak). */
  crs: number;
  crs_observed: number;
  crs_forecast: number | null;
  basis: AlertBasis;
  ttc_min: number | null;
  drivers: Record<string, number>;
  confidence: number;
  corroborated_by: string[];
  opened_at: string;
  opened_at_sim_min: number | null;
  updated_at: string;
  closed_at: string | null;
  state: AlertState;
}

export interface TickMessage {
  type: "tick";
  ts: string;
  zones: ZoneState[];
}

export interface SimMessage {
  type: "sim";
  state: "stopped" | "running" | "paused";
  t_min: number;
  speed: number;
  scenario: string | null;
  duration_min: number;
}

export interface AlertMessage {
  type: "alert";
  ts: string;
  event: "opened" | "updated" | "closed";
  alert: Alert;
}

export type StreamMessage = TickMessage | SimMessage | AlertMessage;
