import type {
  Alert,
  AuditEntry,
  Incident,
  IncidentCategory,
  IncidentStatus,
  PrivacyStatus,
  ReporterRole,
  SimMessage,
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
