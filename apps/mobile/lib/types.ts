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

// ---------------------------------------------------------------------------
// Phase 7 (PRD §10) — everything the Companion needs beyond the map.
// Same hand-sync rule as above: field names match the backend's JSON exactly.
// ---------------------------------------------------------------------------

export type AlertBasis = "observed" | "forecast";
export type AlertState = "open" | "closed";

export interface Alert {
  id: string;
  zone_id: string;
  level: RiskLevel;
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

export type IncidentCategory = "crowd_surge" | "medical" | "barricade" | "lost_person" | "other";
export type IncidentSeverity = "info" | "advisory" | "urgent";
export type IncidentStatus = "new" | "acknowledged" | "resolved";
export type ReporterRole = "citizen" | "marshal";

/** POST /v1/incidents body. Auto zone-tagged by the client (PRD §10.1) —
 * there is no field here a coordinate could live in, which is the same
 * boundary MeshReport draws. */
export interface IncidentCreate {
  zone_id: string;
  category: IncidentCategory;
  reported_by_role: ReporterRole;
  raw_text: string;
  lang: string;
}

export interface Incident {
  id: string;
  zone_id: string;
  category: IncidentCategory;
  severity: IncidentSeverity;
  reported_by_role: ReporterRole;
  raw_text: string;
  lang: string;
  cluster_id: string | null;
  corroboration_count: number;
  status: IncidentStatus;
  summary: string;
  entities: string[];
  normalised_by: "ai" | "heuristic" | null;
  reported_at: string;
  reported_at_sim_min: number;
  updated_at: string;
}

// -- Risk-weighted routing (PRD §4.4, §10.1's Safe Route) --------------------

export interface RouteLeg {
  from_zone: string;
  to_zone: string;
  via: string;
  kind: "edge" | "gate";
  length_m: number;
  walk_seconds: number;
  cost_seconds: number;
  crs_downstream: number;
  counterflow_ratio: number;
  queue_delay_seconds: number;
}

export interface RoutePlan {
  zones: string[];
  legs: RouteLeg[];
  total_length_m: number;
  total_seconds: number;
  cost_seconds: number;
  peak_crs: number;
}

/** `shortest` comes back alongside `safest` so the app can show the route it
 * declined and why — "safest != shortest" is only a claim otherwise. */
export interface SafeRoute {
  from_zone: string;
  to: string;
  safest: RoutePlan;
  shortest: RoutePlan;
  differs: boolean;
  reason: string;
}

// -- Marshal (PRD §10.2) ----------------------------------------------------

export type TaskUrgency = "routine" | "urgent" | "immediate";
export type TaskStatus = "issued" | "accepted" | "en_route" | "on_site" | "complete";

export interface Task {
  id: string;
  marshal_id: string | null;
  zone_id: string;
  instruction: string;
  reason: string;
  urgency: TaskUrgency;
  status: TaskStatus;
  intervention_id: string | null;
  issued_at: string;
  updated_at: string;
  completed_at: string | null;
}

export interface Marshal {
  id: string;
  name: string;
  zone_id: string | null;
  last_seen: string;
  open_tasks: number;
}

export interface UpstreamSource {
  zone_id: string;
  zone_name: string;
  occupancy: number;
  level: RiskLevel;
  distance_m: number;
  eta_min: number;
}

/** PRD §10.2's Zone Brief. The headline is the arrival, not the density. */
export interface ZoneBrief {
  zone_id: string;
  zone_name: string;
  state: ZoneState;
  upstream_people: number;
  upstream_eta_min: number | null;
  sources: UpstreamSource[];
  headline: string;
}
