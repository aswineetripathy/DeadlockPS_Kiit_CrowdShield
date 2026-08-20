// Degraded mode (PRD §10.3) and the settings that survive a restart.
//
// "The moment a network fails is the moment a crowd is most dangerous." A
// safety app that shows a spinner when the tower is congested is not a safety
// app, so everything the phone needs to answer *where am I, how bad is it,
// which way is out* is written to SQLite the moment it arrives and read back
// before any request is made.
//
// Three tables, three jobs:
//
//   cache           the last good copy of a server response, with the wall-
//                   clock time it arrived — that timestamp is what the
//                   staleness banner reads, so it is stored with the value
//                   rather than derived
//   queued_reports  incident reports filed with no connectivity (§10.3's
//                   "queue locally and flush on reconnect"). A report is a
//                   person telling us something is wrong; losing it because
//                   the radio was busy is the one outcome worth writing a
//                   table for
//   kv              consent choice, role, language, marshal id — the answers
//                   to §10.4's first-launch questions, which must not be
//                   asked twice
//
// Nothing sensor-derived is persisted. A coordinate never enters this file:
// lib/mesh.ts resolves a fix to a zone id and discards the fix, and the same
// boundary holds here.

import * as SQLite from "expo-sqlite";

import type { IncidentCreate } from "./types";

const DB_NAME = "crowdshield.db";

let dbPromise: Promise<SQLite.SQLiteDatabase> | null = null;

/** The database, opened once and migrated on first use. */
export function db(): Promise<SQLite.SQLiteDatabase> {
  if (dbPromise === null) {
    dbPromise = SQLite.openDatabaseAsync(DB_NAME).then(async (handle) => {
      // WAL because a report can be queued while a cache write is in flight;
      // both are small and neither should ever wait on the other.
      await handle.execAsync(`
        PRAGMA journal_mode = WAL;
        CREATE TABLE IF NOT EXISTS cache (
          key TEXT PRIMARY KEY NOT NULL,
          value TEXT NOT NULL,
          fetched_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS queued_reports (
          id INTEGER PRIMARY KEY AUTOINCREMENT,
          body TEXT NOT NULL,
          photo_uri TEXT,
          created_at INTEGER NOT NULL
        );
        CREATE TABLE IF NOT EXISTS kv (
          key TEXT PRIMARY KEY NOT NULL,
          value TEXT NOT NULL
        );
      `);
      return handle;
    });
  }
  return dbPromise;
}

// ---------------------------------------------------------------------------
// Cache — the last good copy of anything the app fetches
// ---------------------------------------------------------------------------

export interface Cached<T> {
  value: T;
  fetchedAt: Date;
}

export const CACHE_KEYS = {
  twin: "twin",
  state: "state",
  alerts: "alerts",
  /** One entry per origin zone: the safest way out from there, as last
   * computed by the server. §10.3 asks for "a static safest-exit route" with
   * no connectivity, and a route the risk engine actually scored is a better
   * answer than one this phone re-derives from geometry it cannot score. */
  route: (fromZone: string) => `route:${fromZone}`,
} as const;

export async function cachePut(key: string, value: unknown): Promise<void> {
  const handle = await db();
  await handle.runAsync(
    "INSERT INTO cache (key, value, fetched_at) VALUES (?, ?, ?) " +
      "ON CONFLICT(key) DO UPDATE SET value = excluded.value, fetched_at = excluded.fetched_at",
    key,
    JSON.stringify(value),
    Date.now(),
  );
}

export async function cacheGet<T>(key: string): Promise<Cached<T> | null> {
  const handle = await db();
  const row = await handle.getFirstAsync<{ value: string; fetched_at: number }>(
    "SELECT value, fetched_at FROM cache WHERE key = ?",
    key,
  );
  if (!row) return null;
  try {
    return { value: JSON.parse(row.value) as T, fetchedAt: new Date(row.fetched_at) };
  } catch {
    // A half-written or schema-changed entry is not worth crashing over:
    // treat it as a cache miss and let the next fetch replace it.
    return null;
  }
}

// ---------------------------------------------------------------------------
// Queued reports (PRD §10.3)
// ---------------------------------------------------------------------------

export interface QueuedReport {
  id: number;
  body: IncidentCreate;
  photoUri: string | null;
  createdAt: Date;
}

export async function queueReport(body: IncidentCreate, photoUri?: string | null): Promise<void> {
  const handle = await db();
  await handle.runAsync(
    "INSERT INTO queued_reports (body, photo_uri, created_at) VALUES (?, ?, ?)",
    JSON.stringify(body),
    photoUri ?? null,
    Date.now(),
  );
}

export async function queuedReports(): Promise<QueuedReport[]> {
  const handle = await db();
  const rows = await handle.getAllAsync<{
    id: number;
    body: string;
    photo_uri: string | null;
    created_at: number;
  }>("SELECT id, body, photo_uri, created_at FROM queued_reports ORDER BY created_at ASC");
  return rows.flatMap((row) => {
    try {
      return [
        {
          id: row.id,
          body: JSON.parse(row.body) as IncidentCreate,
          photoUri: row.photo_uri,
          createdAt: new Date(row.created_at),
        },
      ];
    } catch {
      return [];
    }
  });
}

export async function dropQueuedReport(id: number): Promise<void> {
  const handle = await db();
  await handle.runAsync("DELETE FROM queued_reports WHERE id = ?", id);
}

export async function queuedReportCount(): Promise<number> {
  const handle = await db();
  const row = await handle.getFirstAsync<{ n: number }>("SELECT COUNT(*) AS n FROM queued_reports");
  return row?.n ?? 0;
}

// ---------------------------------------------------------------------------
// Settings (PRD §10.4's answers, and the role switch in §10)
// ---------------------------------------------------------------------------

export async function kvGet(key: string): Promise<string | null> {
  const handle = await db();
  const row = await handle.getFirstAsync<{ value: string }>("SELECT value FROM kv WHERE key = ?", key);
  return row?.value ?? null;
}

export async function kvSet(key: string, value: string): Promise<void> {
  const handle = await db();
  await handle.runAsync(
    "INSERT INTO kv (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
    key,
    value,
  );
}

/** Everything this app has stored about its own user. Used by the Privacy
 * screen's "forget me" control (PRD §10.1) — which has to be able to say
 * exactly what it deleted, so it deletes everything and says so. */
export async function forgetEverything(): Promise<void> {
  const handle = await db();
  await handle.execAsync("DELETE FROM kv; DELETE FROM cache; DELETE FROM queued_reports;");
}
