import type { SimMessage, TwinVenue, ZoneState } from "../types";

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
