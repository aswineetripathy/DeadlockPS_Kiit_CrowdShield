import type {
  AfterActionReport,
  AIStatus,
  Alert,
  AppliedIntervention,
  BroadcastDraft,
  AuditEntry,
  Broadcast,
  Incident,
  IncidentCategory,
  IncidentStatus,
  InterventionAction,
  InterventionOutcome,
  PrivacyStatus,
  RecommendationSet,
  ReporterRole,
  SafeRoute,
  SimMessage,
  Task,
  TaskStatus,
  TwinVenue,
  ZoneForecast,
  ZoneState,
} from "../types";

// Vite dev server proxies /v1 and /healthz to the API (see vite.config.ts)
// so the same relative paths work in dev and in a same-origin production
// deploy without an env-specific base URL.
const BASE = "";

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) {
    const body = await res.text().catch(() => "");
    throw new Error(`${res.status} ${res.statusText}: ${body}`);
  }
  return res.json() as Promise<T>;
}

export const api = {
  getTwin: () => fetch(`${BASE}/v1/twin`).then((r) => json<TwinVenue>(r)),
  getState: () => fetch(`${BASE}/v1/state`).then((r) => json<ZoneState[]>(r)),
  getSimStatus: () => fetch(`${BASE}/v1/sim/status`).then((r) => json<SimMessage>(r)),
  getZoneHistory: (zoneId: string, window: string) =>
    fetch(`${BASE}/v1/zones/${zoneId}/history?window=${window}`).then((r) => json<ZoneState[]>(r)),
  getZoneForecast: (zoneId: string) => fetch(`${BASE}/v1/zones/${zoneId}/forecast`).then((r) => json<ZoneForecast>(r)),
  getAlerts: (active = false) => fetch(`${BASE}/v1/alerts?active=${active}`).then((r) => json<Alert[]>(r)),
  acknowledgeAlert: (alertId: string) =>
    fetch(`${BASE}/v1/alerts/${alertId}`, {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ state: "acknowledged" }),
    }).then((r) => json<Alert>(r)),

  getPrivacyStatus: () => fetch(`${BASE}/v1/privacy/status`).then((r) => json<PrivacyStatus>(r)),

  getIncidents: () => fetch(`${BASE}/v1/incidents`).then((r) => json<Incident[]>(r)),
  reportIncident: (body: { zone_id: string; category: IncidentCategory; reported_by_role?: ReporterRole; raw_text?: string }) =>
    fetch(`${BASE}/v1/incidents`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }).then((r) => json<Incident>(r)),
  setIncidentStatus: (incidentId: string, status: IncidentStatus) =>
    fetch(`${BASE}/v1/incidents/${incidentId}`, {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ status }),
    }).then((r) => json<Incident>(r)),

  // Interventions (PRD §7, §11.2). The sweep is ~0.2 s of server CPU, so
  // recommendations are fetched when an operator asks for them and pushed
  // over the WS when an alert opens — never polled.
  recommend: (zoneId: string) =>
    fetch(`${BASE}/v1/interventions/recommend?zone=${zoneId}`).then((r) => json<RecommendationSet>(r)),
  simulateIntervention: (zoneId: string, actions: InterventionAction[]) =>
    fetch(`${BASE}/v1/interventions/simulate`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ zone_id: zoneId, actions }),
    }).then((r) => json<InterventionOutcome>(r)),
  applyIntervention: (body: {
    zone_id: string;
    recommendation_id?: string;
    actions?: InterventionAction[];
    approved_by: string;
    note?: string;
  }) =>
    fetch(`${BASE}/v1/interventions/apply`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }).then((r) => json<AppliedIntervention>(r)),
  getInterventions: () => fetch(`${BASE}/v1/interventions`).then((r) => json<AppliedIntervention[]>(r)),
  getBroadcasts: () => fetch(`${BASE}/v1/broadcasts`).then((r) => json<Broadcast[]>(r)),

  getTasks: () => fetch(`${BASE}/v1/tasks`).then((r) => json<Task[]>(r)),
  setTaskStatus: (taskId: string, status: TaskStatus) =>
    fetch(`${BASE}/v1/tasks/${taskId}`, {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ status }),
    }).then((r) => json<Task>(r)),

  // AI layer (PRD §8). The copilot turn is a POST that streams, so it is not
  // reachable through `EventSource` — the caller reads the body with
  // `readSSE` from ../lib/sse.
  getAIStatus: () => fetch(`${BASE}/v1/ai/status`).then((r) => json<AIStatus>(r)),
  copilotMessage: (
    body: { message: string; zone_id?: string | null; history: { role: string; content: string }[] },
    signal?: AbortSignal,
  ) =>
    fetch(`${BASE}/v1/copilot/message`, {
      method: "POST",
      headers: { "content-type": "application/json", accept: "text/event-stream" },
      body: JSON.stringify(body),
      signal,
    }),

  draftBroadcast: (body: { zone_ids: string[]; intent: string; severity?: string }) =>
    fetch(`${BASE}/v1/broadcast/draft`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }).then((r) => json<BroadcastDraft>(r)),
  sendBroadcast: (body: {
    zone_ids: string[];
    severity: string;
    languages: Record<string, string>;
    sms_short?: Record<string, string>;
    pa_script?: Record<string, string>;
    approved_by: string;
  }) =>
    fetch(`${BASE}/v1/broadcast`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }).then((r) => json<Broadcast>(r)),

  getReports: () => fetch(`${BASE}/v1/reports`).then((r) => json<AfterActionReport[]>(r)),
  afterActionReport: (subject: string, signal?: AbortSignal) =>
    fetch(`${BASE}/v1/reports/after-action/${subject}`, { signal }),

  /** Approve a copilot proposal by sending the request it carries. The
   * proposal *is* the request, so there is no second code path in which an
   * approved action could mean something other than what was proposed. */
  approveProposal: (proposal: { endpoint: string; payload: Record<string, unknown> }, extra: Record<string, unknown> = {}) =>
    fetch(`${BASE}${proposal.endpoint}`, {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ ...proposal.payload, ...extra }),
    }).then((r) => json<unknown>(r)),

  getSafeRoute: (fromZone: string, to = "EXIT") =>
    fetch(`${BASE}/v1/routes/safe?from=${fromZone}&to=${to}`).then((r) => json<SafeRoute>(r)),

  getAudit: () => fetch(`${BASE}/v1/audit`).then((r) => json<AuditEntry[]>(r)),
  verifyAudit: () => fetch(`${BASE}/v1/audit/verify`).then((r) => json<{ intact: boolean; entries: number }>(r)),

  simStart: () => post("start"),
  simPause: () => post("pause"),
  simReset: () => post("reset"),
  simSeek: (t_min: number) => post("seek", { t_min }),
  simSpeed: (speed: number) => post("speed", { speed }),
};

function post(action: string, extra: Record<string, number> = {}) {
  return fetch(`${BASE}/v1/sim/control`, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify({ action, ...extra }),
  }).then((r) => json<SimMessage>(r));
}
