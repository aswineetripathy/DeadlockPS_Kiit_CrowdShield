// One place that knows what this phone knows (PRD §10).
//
// Every screen reads the venue from here rather than fetching its own copy,
// for three reasons that all matter on a phone in a crowd: one poll instead of
// five, one cache write instead of five, and — the important one — one answer.
// A Home screen saying "Comfortable" beside a Map drawing the same zone red,
// because their fetches landed a second apart, is worse than either being
// wrong on its own.
//
// **Cache first, network second, always.** Nothing here waits on a request
// before it renders: the last good copy comes out of SQLite (lib/db.ts) and
// goes on screen, then the network either refreshes it or does not.
// `lastUpdated` is what the staleness banner reads, and it is the time the
// data *arrived*, not the time it was asked for.

import { createContext, useCallback, useContext, useEffect, useMemo, useState } from "react";
import type { ReactNode } from "react";

import { api } from "./api";
import { CACHE_KEYS, cacheGet, cachePut, dropQueuedReport, kvGet, kvSet, queuedReportCount, queuedReports } from "./db";
import { deviceLanguage, translate } from "./i18n";
import type { Lang, StringKey } from "./i18n";
import { useDeviceZone, useMeshReporter } from "./mesh";
import type { DeviceZone } from "./mesh";
import type { Alert, TwinVenue, ZoneState } from "./types";

/** PRD §10.4's two equally-weighted answers. `null` means the question has
 * not been asked yet, which is the only state that shows the consent screen. */
export type Consent = "contribute" | "alerts_only";
export type Role = "visitor" | "marshal";

const KV = {
  consent: "consent",
  role: "role",
  lang: "lang",
  marshalId: "marshal_id",
  marshalName: "marshal_name",
  simulatedZone: "dev_simulated_zone",
} as const;

const POLL_INTERVAL_MS = 4000;

export interface AppState {
  /** Settings have been read back from SQLite. Until then the app renders
   * nothing rather than flashing the consent screen at someone who already
   * answered it. */
  ready: boolean;

  consent: Consent | null;
  role: Role;
  lang: Lang;
  marshalId: string;
  marshalName: string;
  setConsent: (consent: Consent) => Promise<void>;
  setRole: (role: Role) => Promise<void>;
  setLang: (lang: Lang) => Promise<void>;
  setMarshalIdentity: (id: string, name: string) => Promise<void>;

  /** Translate, in the currently chosen language. */
  t: (key: StringKey, n?: string | number) => string;

  twin: TwinVenue | null;
  zones: Record<string, ZoneState>;
  alerts: Alert[];
  device: DeviceZone;
  /** The zone this phone is in, when it is in one. */
  zoneId: string | null;

  /** **Development only.** Stand in a zone without being in it.
   *
   * The venue is a real place with real coordinates (Bhubaneswar), and the
   * point-in-polygon test in lib/geo.ts is honest about a phone that is
   * somewhere else — it says so, which is the correct answer and a useless one
   * if you are trying to test the app from anywhere on Earth except that
   * field.
   *
   * So this substitutes the resolved zone at its source, which means every
   * consumer — Home, the route origin, report tagging, marshal presence, the
   * notification filter — exercises exactly the code it would in the venue.
   * It is not a second notion of "your zone"; there is still only one.
   *
   * `__DEV__`-gated, so it cannot exist in a release build: a stored value is
   * ignored there and the control is never rendered. It does not touch the
   * privacy boundary — still zone-level, still transmitted only with consent.
   */
  simulatedZoneId: string | null;
  setSimulatedZoneId: (zoneId: string | null) => Promise<void>;

  online: boolean;
  lastUpdated: Date | null;
  refresh: () => void;
  queued: number;
  /** Re-count the offline queue after a screen has added to it. */
  refreshQueue: () => void;
}

const AppStateContext = createContext<AppState | null>(null);

export function useApp(): AppState {
  const value = useContext(AppStateContext);
  if (value === null) throw new Error("useApp must be used inside <AppProvider>");
  return value;
}

export function AppProvider({ children }: { children: ReactNode }) {
  const [ready, setReady] = useState(false);
  const [consent, setConsentState] = useState<Consent | null>(null);
  const [role, setRoleState] = useState<Role>("visitor");
  const [lang, setLangState] = useState<Lang>("en");
  const [marshalId, setMarshalId] = useState("");
  const [marshalName, setMarshalName] = useState("");
  const [simulatedZoneId, setSimulatedZoneIdState] = useState<string | null>(null);

  const [twin, setTwin] = useState<TwinVenue | null>(null);
  const [zones, setZones] = useState<Record<string, ZoneState>>({});
  const [alerts, setAlerts] = useState<Alert[]>([]);
  const [online, setOnline] = useState(false);
  const [lastUpdated, setLastUpdated] = useState<Date | null>(null);
  const [queued, setQueued] = useState(0);
  const [tick, setTick] = useState(0);

  // -- Settings, and the cached venue, before anything is fetched ----------
  useEffect(() => {
    let cancelled = false;
    (async () => {
      const [storedConsent, storedRole, storedLang, storedId, storedName] = await Promise.all([
        kvGet(KV.consent),
        kvGet(KV.role),
        kvGet(KV.lang),
        kvGet(KV.marshalId),
        kvGet(KV.marshalName),
      ]);
      if (cancelled) return;
      if (storedConsent === "contribute" || storedConsent === "alerts_only") setConsentState(storedConsent);
      if (storedRole === "marshal" || storedRole === "visitor") setRoleState(storedRole);
      setLangState((storedLang as Lang) || deviceLanguage());
      // A marshal id is issued once per install and then reused, so a phone
      // that was reassigned mid-shift does not fork the roster.
      const id = storedId || `M-${Math.floor(Math.random() * 9000 + 1000)}`;
      if (!storedId) await kvSet(KV.marshalId, id);
      setMarshalId(id);
      setMarshalName(storedName || "");
      if (__DEV__) {
        setSimulatedZoneIdState((await kvGet(KV.simulatedZone)) || null);
      }

      // §10.3: the map and the zone list must render with no network at all.
      const [cachedTwin, cachedState, cachedAlerts] = await Promise.all([
        cacheGet<TwinVenue>(CACHE_KEYS.twin),
        cacheGet<ZoneState[]>(CACHE_KEYS.state),
        cacheGet<Alert[]>(CACHE_KEYS.alerts),
      ]);
      if (cancelled) return;
      if (cachedTwin) setTwin(cachedTwin.value);
      if (cachedState) {
        setZones(Object.fromEntries(cachedState.value.map((z) => [z.zone_id, z])));
        setLastUpdated(cachedState.fetchedAt);
      }
      if (cachedAlerts) setAlerts(cachedAlerts.value);
      setQueued(await queuedReportCount());
      setReady(true);
    })();
    return () => {
      cancelled = true;
    };
  }, []);

  // -- The venue graph: fetched once, cached forever ----------------------
  useEffect(() => {
    if (!ready) return;
    let cancelled = false;
    api
      .getTwin()
      .then(async (fetched) => {
        if (cancelled) return;
        setTwin(fetched);
        await cachePut(CACHE_KEYS.twin, fetched);
      })
      .catch(() => {
        // Cached geometry is already on screen, and a venue's geometry does
        // not change during an event. Nothing to say.
      });
    return () => {
      cancelled = true;
    };
  }, [ready, tick]);

  // -- Live state, and the queue flush that rides on it -------------------
  const poll = useCallback(async () => {
    try {
      const [state, active] = await Promise.all([api.getState(), api.getAlerts(true)]);
      setZones(Object.fromEntries(state.map((z) => [z.zone_id, z])));
      setAlerts(active);
      const arrived = new Date();
      setLastUpdated(arrived);
      setOnline(true);
      await Promise.all([cachePut(CACHE_KEYS.state, state), cachePut(CACHE_KEYS.alerts, active)]);

      // §10.3's "queue locally and flush on reconnect". This is the moment
      // connectivity is known-good, so it is the moment to try — rather than
      // a timer that guesses, or a screen that only flushes while open.
      const pending = await queuedReports();
      for (const report of pending) {
        try {
          await api.postIncident(report.body);
          await dropQueuedReport(report.id);
        } catch {
          break; // still down, or the server rejected it — try the rest later
        }
      }
      setQueued(await queuedReportCount());
    } catch {
      setOnline(false);
    }
  }, []);

  useEffect(() => {
    if (!ready) return;
    poll();
    const timer = setInterval(poll, POLL_INTERVAL_MS);
    return () => clearInterval(timer);
  }, [ready, poll, tick]);

  // -- Sensing (PRD §5.2, §10.4) ------------------------------------------
  // The resolver runs for anyone who has answered the consent question at
  // all: knowing your own zone is how you get a zone-scoped alert and a route
  // out. Only the reporter is gated on "contribute".
  const resolved = useDeviceZone(twin, ready && consent !== null);
  // Substituted at the source, so there is exactly one "your zone" in the app.
  const device = useMemo<DeviceZone>(
    () =>
      __DEV__ && simulatedZoneId
        ? { ...resolved, zoneId: simulatedZoneId, located: true }
        : resolved,
    [resolved, simulatedZoneId],
  );
  useMeshReporter(device, consent === "contribute");

  // -- A marshal's phone reports in, so the roster is real ----------------
  useEffect(() => {
    if (!ready || role !== "marshal" || !marshalId) return;
    const beat = () => {
      api.checkIn(marshalId, device.zoneId, marshalName).catch(() => {
        // Presence is a nicety; failing to register must never block the
        // task inbox, which is the screen that actually matters.
      });
    };
    beat();
    const timer = setInterval(beat, 60_000);
    return () => clearInterval(timer);
  }, [ready, role, marshalId, marshalName, device.zoneId]);

  const setConsent = useCallback(async (next: Consent) => {
    setConsentState(next);
    await kvSet(KV.consent, next);
  }, []);
  const setRole = useCallback(async (next: Role) => {
    setRoleState(next);
    await kvSet(KV.role, next);
  }, []);
  const setLang = useCallback(async (next: Lang) => {
    setLangState(next);
    await kvSet(KV.lang, next);
  }, []);
  const setMarshalIdentity = useCallback(async (id: string, name: string) => {
    setMarshalId(id);
    setMarshalName(name);
    await Promise.all([kvSet(KV.marshalId, id), kvSet(KV.marshalName, name)]);
  }, []);

  const setSimulatedZoneId = useCallback(async (zoneId: string | null) => {
    setSimulatedZoneIdState(zoneId);
    await kvSet(KV.simulatedZone, zoneId ?? "");
  }, []);

  const refreshQueue = useCallback(() => {
    queuedReportCount().then(setQueued);
  }, []);

  const t = useCallback((key: StringKey, n?: string | number) => translate(lang, key, n), [lang]);

  const value = useMemo<AppState>(
    () => ({
      ready,
      consent,
      role,
      lang,
      marshalId,
      marshalName,
      setConsent,
      setRole,
      setLang,
      setMarshalIdentity,
      simulatedZoneId,
      setSimulatedZoneId,
      t,
      twin,
      zones,
      alerts,
      device,
      zoneId: device.zoneId,
      online,
      lastUpdated,
      refresh: () => setTick((n) => n + 1),
      queued,
      refreshQueue,
    }),
    [
      ready, consent, role, lang, marshalId, marshalName, setConsent, setRole, setLang,
      setMarshalIdentity, simulatedZoneId, setSimulatedZoneId, t, twin, zones, alerts, device,
      online, lastUpdated, queued, refreshQueue,
    ],
  );

  return <AppStateContext.Provider value={value}>{children}</AppStateContext.Provider>;
}

/** "Updated 4 min ago", in the current language. Its own function because
 * three screens show it and PRD §10.3 makes it load-bearing: a cached map
 * with no honest age on it is worse than no map. */
export function useStaleness(): string | null {
  const { lastUpdated, t } = useApp();
  // Re-render on a timer so the banner ages while someone is looking at it.
  const [, setNow] = useState(Date.now());
  useEffect(() => {
    const timer = setInterval(() => setNow(Date.now()), 15_000);
    return () => clearInterval(timer);
  }, []);
  if (!lastUpdated) return null;
  const seconds = Math.max(0, (Date.now() - lastUpdated.getTime()) / 1000);
  if (seconds < 60) return t("common.updated", t("common.justNow"));
  if (seconds < 3600) return t("common.updated", t("common.minAgo", Math.floor(seconds / 60)));
  return t("common.updated", t("common.hoursAgo", Math.floor(seconds / 3600)));
}

/** The freshest reading for one zone, or null. Screens use this rather than
 * indexing `zones` so an unknown zone id is a render decision, not a crash. */
export function useZoneState(zoneId: string | null | undefined): ZoneState | null {
  const { zones } = useApp();
  return zoneId ? (zones[zoneId] ?? null) : null;
}
