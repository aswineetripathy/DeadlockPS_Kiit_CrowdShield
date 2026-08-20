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

/** Carries the whole set, not just the options: answering the push with a
 * GET would re-run the sweep rather than read a cache. */
export interface RecommendationMessage extends Omit<RecommendationSet, "generated_at"> {
  type: "recommendation";
  ts: string;
}

export interface ActionMessage {
  type: "action";
  ts: string;
  action: AppliedIntervention;
}

export interface BroadcastMessage {
  type: "broadcast";
  ts: string;
  broadcast: Broadcast;
}

export interface IncidentMessage {
  type: "incident";
  ts: string;
  incident: Incident;
}

export interface TaskMessage {
  type: "task";
  ts: string;
  event: "dispatched" | "updated";
  task: Task;
}

export type StreamMessage =
  | TickMessage
  | SimMessage
  | AlertMessage
  | RecommendationMessage
  | ActionMessage
  | BroadcastMessage
  | IncidentMessage
  | TaskMessage;

export interface ForecastPoint {
  t_min_ahead: number;
  crs: number;
  pressure: number;
}

export interface ZoneForecast {
  zone_id: string;
  ttc_min: number | null;
  peak_crs: number;
  peak_at_min: number;
  trajectory: ForecastPoint[];
}

export interface PrivacyStatus {
  k_anonymity: number;
  dp_epsilon: number;
  reporting_zones: string[];
  suppressed_zones: string[];
  distinct_reporters: number;
}

export interface AuditEntry {
  seq: number;
  ts: string;
  actor: string;
  event_type: string;
  payload: Record<string, unknown>;
  payload_hash: string;
  prev_hash: string;
  hash: string;
}

export type IncidentCategory = "crowd_surge" | "medical" | "barricade" | "lost_person" | "other";
export type IncidentStatus = "new" | "acknowledged" | "resolved";
export type ReporterRole = "citizen" | "marshal";

export interface Incident {
  id: string;
  zone_id: string;
  category: IncidentCategory;
  severity: "info" | "advisory" | "urgent";
  reported_by_role: ReporterRole;
  raw_text: string;
  lang: string;
  cluster_id: string | null;
  corroboration_count: number;
  status: IncidentStatus;
  /** Phase 6 (PRD §8.3). `normalised_by` says whether Claude read the report
   * or whether it was grouped by zone and dropdown — different claims. */
  summary: string;
  entities: string[];
  normalised_by: "ai" | "heuristic" | null;
  reported_at: string;
  reported_at_sim_min: number;
  updated_at: string;
}

// -- Intervention engine (PRD §7, §11.2) ------------------------------------

export type ActionType =
  | "OPEN_GATE"
  | "CLOSE_GATE"
  | "METER_GATE"
  | "ONE_WAY"
  | "OPEN_EMERGENCY_EXIT"
  | "DIVERT"
  | "DEPLOY_MARSHALS"
  | "BROADCAST";

export interface InterventionAction {
  type: ActionType;
  target: string;
  params: Record<string, string | number>;
  /** The real-world instruction, generated server-side so the card, the
   * marshal's task and the ledger all quote the same words. */
  label: string;
  cost: number;
}

export interface ProjectedOutcome {
  peak_pressure: number;
  peak_pressure_zone: number;
  peak_crs_zone: number;
  ttc_min: number | null;
  peak_exposed: number;
  trajectory: ForecastPoint[];
}

/** Negative is better for pressure and exposure; positive is better for lead
 * time — the same convention PRD §7.3's card prints. */
export interface OutcomeDelta {
  peak_pressure_pct: number;
  peak_pressure_zone_pct: number;
  ttc_gained_min: number;
  exposed: number;
}

export interface Recommendation {
  id: string;
  rank: number;
  actions: InterventionAction[];
  score: number;
  cost: number;
  projected: ProjectedOutcome;
  delta: OutcomeDelta;
  rationale: string;
}

export interface RecommendationSet {
  zone_id: string;
  generated_at: string;
  sim_t_min: number;
  horizon_min: number;
  baseline: ProjectedOutcome;
  options: Recommendation[];
  candidates_evaluated: number;
  sweep_ms: number;
}

export interface InterventionOutcome {
  zone_id: string;
  actions: InterventionAction[];
  horizon_min: number;
  baseline: ProjectedOutcome;
  projected: ProjectedOutcome;
  delta: OutcomeDelta;
  score: number;
}

export interface AppliedIntervention {
  id: string;
  zone_id: string;
  actions: InterventionAction[];
  baseline: ProjectedOutcome;
  predicted: ProjectedOutcome;
  delta: OutcomeDelta;
  approved_by: string;
  note: string;
  approved_at: string;
  approved_at_sim_min: number;
  task_ids: string[];
  broadcast_id: string | null;
  /** The observed curve since approval, on the same clock as
   * `predicted.trajectory` — PRD §7.4's predicted-vs-actual overlay. */
  actual: ForecastPoint[];
  actual_peak_crs: number;
}

export type TaskUrgency = "routine" | "urgent" | "immediate";
export type TaskStatus = "issued" | "accepted" | "en_route" | "on_site" | "complete";

export interface Task {
  id: string;
  /** Unset means queued for the zone rather than addressed to a person. */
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

export interface Broadcast {
  id: string;
  zone_ids: string[];
  severity: "info" | "advisory" | "urgent";
  /** Phase 5 composes one entry; PRD §8.2's eight-language generation is Phase 6. */
  languages: Record<string, string>;
  approved_by: string;
  intervention_id: string | null;
  sent_at: string;
  recipients_est: number;
}

// -- Risk-weighted routing (PRD §4.4, §11.2) --------------------------------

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

export interface SafeRoute {
  from_zone: string;
  to: string;
  safest: RoutePlan;
  shortest: RoutePlan;
  differs: boolean;
  reason: string;
}

// -- AI layer (PRD §8, §11.3) -----------------------------------------------

export interface AIStatus {
  available: boolean;
  /** Which AIProvider the server selected — "anthropic" or "openrouter". */
  provider: string;
  model: string;
  /** Why not, when unavailable — names the variable to set. */
  reason: string | null;
  languages: string[];
  capabilities: Record<string, boolean>;
}

export type CopilotProposalKind = "broadcast" | "marshals" | "intervention";

/** Something the copilot wants an operator to do. `endpoint` and `payload`
 * are the literal request an Approve click sends — the proposal is not a
 * description of an action taken elsewhere, it *is* the action, unsent. */
export interface CopilotProposal {
  id: string;
  kind: CopilotProposalKind;
  zone_id: string;
  summary: string;
  endpoint: string;
  payload: Record<string, unknown>;
  created_at: string;
}

export interface BroadcastDraft {
  severity: "info" | "advisory" | "urgent";
  languages: Record<string, string>;
  sms_short: Record<string, string>;
  pa_script: Record<string, string>;
  rationale: string;
}

export interface AfterActionReport {
  id: string;
  subject: string;
  title: string;
  markdown: string;
  generated_at: string;
  sim_t_min: number;
}
