import type {
  Alert,
  Incident,
  IncidentCreate,
  Marshal,
  MeshReport,
  SafeRoute,
  Task,
  TaskStatus,
  TwinVenue,
  ZoneBrief,
  ZoneState,
} from "./types";

// A phone is a separate device from whatever machine runs the backend, so
// (unlike the dashboard's dev proxy) there's no same-origin relative path
// to fall back on — the API host must be reachable on the network. Expo
// inlines EXPO_PUBLIC_* vars at build time; default to localhost for
// simulator/emulator use, where it maps back to the dev machine.
export const API_BASE_URL = process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000";

// A phone on a congested venue network fails slowly, not cleanly. Without a
// deadline the offline path (PRD §10.3) never runs — the app just waits, which
// is the failure mode the whole degraded mode exists to prevent.
const TIMEOUT_MS = 6000;

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), TIMEOUT_MS);
  try {
    return await json<T>(await fetch(`${API_BASE_URL}${path}`, { ...init, signal: controller.signal }));
  } finally {
    clearTimeout(timer);
  }
}

function post<T>(path: string, body: unknown): Promise<T> {
  return request<T>(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
}

export const api = {
  getTwin: () => request<TwinVenue>("/v1/twin"),
  getState: () => request<ZoneState[]>("/v1/state"),
  getAlerts: (active = true) => request<Alert[]>(`/v1/alerts?active=${active}`),

  // Lane A's real door (PRD §5.2) — raw per-phone reports, already stripped
  // to zone_id/motion_state/speed_bucket/ephemeral_id/ts before they ever
  // reach this function. See lib/mesh.ts for what builds them.
  postMeshReports: (reports: MeshReport[]) =>
    post<{ accepted: number }>("/v1/mesh/reports", { reports }),

  // -- Visitor (PRD §10.1) --------------------------------------------------

  /** Risk-weighted route out, or to a named zone. `to` is a zone id or EXIT. */
  getSafeRoute: (fromZone: string, to = "EXIT") =>
    request<SafeRoute>(`/v1/routes/safe?from=${encodeURIComponent(fromZone)}&to=${encodeURIComponent(to)}`),

  /** File a report. Zone-tagged by the caller from the phone's own resolved
   * zone — §10.1's "no manual location entry". */
  postIncident: (body: IncidentCreate) => post<Incident>("/v1/incidents", body),

  // -- Marshal (PRD §10.2) --------------------------------------------------

  getTasks: (marshalId?: string) =>
    request<Task[]>(`/v1/tasks${marshalId ? `?marshal=${encodeURIComponent(marshalId)}` : ""}`),

  getZoneTasks: (zoneId: string) => request<Task[]>(`/v1/tasks?zone=${encodeURIComponent(zoneId)}`),

  setTaskStatus: (taskId: string, status: TaskStatus) =>
    request<Task>(`/v1/tasks/${taskId}`, {
      method: "PATCH",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ status }),
    }),

  /** Claim a zone-queued task by re-issuing it to this marshal. The task
   * store's `assign` is what `POST /v1/marshals/{id}/tasks` reaches. */
  claimTask: (marshalId: string, body: { zone_id: string; instruction: string; reason?: string; urgency?: string }) =>
    post<Task>(`/v1/marshals/${encodeURIComponent(marshalId)}/tasks`, body),

  getZoneBrief: (zoneId: string) => request<ZoneBrief>(`/v1/zones/${encodeURIComponent(zoneId)}/brief`),

  getRoster: () => request<Marshal[]>("/v1/marshals"),

  /** Report in. Zone-level only — see apps/api/app/marshals.py for why this
   * is the one identified record in the system. */
  checkIn: (marshalId: string, zoneId: string | null, name: string) =>
    post<Marshal>(`/v1/marshals/${encodeURIComponent(marshalId)}/presence`, { zone_id: zoneId, name }),
};
