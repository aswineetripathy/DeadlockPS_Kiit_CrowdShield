import type { TwinVenue, ZoneState } from "./types";

// A phone is a separate device from whatever machine runs the backend, so
// (unlike the dashboard's dev proxy) there's no same-origin relative path
// to fall back on — the API host must be reachable on the network. Expo
// inlines EXPO_PUBLIC_* vars at build time; default to localhost for
// simulator/emulator use, where it maps back to the dev machine.
export const API_BASE_URL = process.env.EXPO_PUBLIC_API_URL ?? "http://localhost:8000";

async function json<T>(res: Response): Promise<T> {
  if (!res.ok) throw new Error(`${res.status} ${res.statusText}`);
  return res.json() as Promise<T>;
}

export const api = {
  getTwin: () => fetch(`${API_BASE_URL}/v1/twin`).then((r) => json<TwinVenue>(r)),
  getState: () => fetch(`${API_BASE_URL}/v1/state`).then((r) => json<ZoneState[]>(r)),
};
