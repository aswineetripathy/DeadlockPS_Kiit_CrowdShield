// Mirrors apps/api/app/schemas.py — kept in sync by hand across both
// frontends (dashboard/src/types.ts is the other copy); no shared package
// for a 5-day solo build, but field names match the backend's JSON exactly.

export type RiskLevel = "green" | "amber" | "orange" | "red" | "critical";
export type ZoneType = "corridor" | "plaza" | "queue" | "gate" | "exit" | "facility";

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
  state: string;
  counterflow_ratio: number;
}

export interface Gate {
  id: string;
  name: string;
  zone_id: string;
  kind: "entry" | "exit";
  emergency: boolean;
  state: "open" | "closed" | "metered";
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

// PRD §5.2 — the on-device sensing contract. Nothing finer than these ever
// crosses the privacy boundary; see lib/mesh.ts.
export type MotionState = "still" | "walking" | "jostling";
export type SpeedBucket = "stationary" | "slow" | "normal" | "fast";

export interface MeshReport {
  zone_id: string;
  motion_state: MotionState;
  speed_bucket: SpeedBucket;
  ephemeral_id: string;
  ts: string;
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
