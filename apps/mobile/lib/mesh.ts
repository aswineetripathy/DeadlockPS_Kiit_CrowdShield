// Lane A, real door (PRD §5.2) — the on-device pipeline that turns raw
// sensors into the five fields that are allowed to cross the privacy
// boundary, and nothing else:
//
//   expo-location (Balanced, ~100 m)  ─┐
//   expo-sensors accelerometer @ 20 Hz ┤
//                                      ▼
//     point-in-polygon vs. the cached twin  →  zone_id      (lib/geo.ts)
//     accel variance windowing              →  motion_state
//     consecutive-fix displacement / Δt     →  speed_bucket
//   ───────────────────── PRIVACY BOUNDARY ─────────────────────
//     transmit ONLY { zone_id, motion_state, speed_bucket,
//                      ephemeral_id, ts }      every 12 s
//
// A raw coordinate is read here (that's what expo-location returns) but
// never constructed into anything this module exports or sends — it is
// consumed by resolveZone/haversineM and discarded. See app/schemas.py's
// MeshReport, which has no field capable of holding one.
//
// **The two halves are separate hooks, and that separation is PRD §10.4.**
// `useDeviceZone` is everything above the boundary: it runs whenever the app
// knows which twin it is in, because a person who chose "Alerts only" still
// needs their phone to work out which zone they are standing in — that is how
// they get a zone-scoped alert and a route out. `useMeshReporter` is the
// transmit half, and only it is gated on consent. "Alerts only" is a fully
// functional mode, not a degraded one, and the way to make that true is for
// the sensing that serves *you* to be independent of the sensing that serves
// the venue.

import * as Location from "expo-location";
import { useEffect, useRef, useState } from "react";
import { Accelerometer } from "expo-sensors";
import { api } from "./api";
import { haversineM, resolveZone } from "./geo";
import type { MeshReport, MotionState, SpeedBucket, TwinVenue } from "./types";

// Mirrors config.yaml, by hand, like lib/types.ts already does for the
// server's schemas — see that file's header comment.
const REPORT_INTERVAL_MS = 12_000; // mesh.report_interval_seconds
const ID_ROTATION_MS = 15 * 60_000; // privacy.id_rotation_minutes
const ACCEL_SAMPLE_HZ = 20; // PRD §5.2
const MOTION_WINDOW_SIZE = ACCEL_SAMPLE_HZ * 2; // 2 s rolling window
const STILL_MAX_VARIANCE = 0.05; // PRD §5.2's three thresholds, verbatim
const JOSTLING_MIN_VARIANCE = 0.8;

// mesh.speed_bucket_ms
const SPEED_BUCKETS: [SpeedBucket, number][] = [
  ["stationary", 0.0],
  ["slow", 0.47],
  ["normal", 1.34],
  ["fast", 2.0],
];

function nearestSpeedBucket(speedMs: number): SpeedBucket {
  let best: SpeedBucket = "stationary";
  let bestDelta = Infinity;
  for (const [bucket, ms] of SPEED_BUCKETS) {
    const delta = Math.abs(ms - speedMs);
    if (delta < bestDelta) {
      best = bucket;
      bestDelta = delta;
    }
  }
  return best;
}

/** Not a security token — an anonymous, short-lived tag so k-anonymity
 * dedupe (app/privacy.py::dedupe) can tell "the same phone reported twice"
 * from "two phones reported once", nothing more. Rotated every
 * ID_ROTATION_MS; never persisted past that. */
function randomEphemeralId(): string {
  let s = "";
  for (let i = 0; i < 32; i++) s += Math.floor(Math.random() * 16).toString(16);
  return s;
}

/** PRD §5.2's motion classifier: "deliberately not ML — three thresholds on
 * the rolling variance of accelerometer magnitude." Defaults to the
 * middle, least-alarming class until a full window has accumulated. */
function classifyMotion(samples: number[]): MotionState {
  if (samples.length < MOTION_WINDOW_SIZE) return "walking";
  const mean = samples.reduce((s, v) => s + v, 0) / samples.length;
  const variance = samples.reduce((s, v) => s + (v - mean) ** 2, 0) / samples.length;
  if (variance < STILL_MAX_VARIANCE) return "still";
  if (variance >= JOSTLING_MIN_VARIANCE) return "jostling";
  return "walking";
}

// ---------------------------------------------------------------------------
// Above the boundary — what the phone works out about itself
// ---------------------------------------------------------------------------

export interface DeviceZone {
  /** The zone this phone is standing in, or null when it is outside every
   * zone in the twin — which is a real answer, not a failure. */
  zoneId: string | null;
  motionState: MotionState | null;
  speedBucket: SpeedBucket;
  /** False until the person has granted location permission. Everything else
   * in the app still works; only "which zone are you in" does not. */
  located: boolean;
  error: string | null;
}

const IDLE_DEVICE: DeviceZone = {
  zoneId: null,
  motionState: null,
  speedBucket: "stationary",
  located: false,
  error: null,
};

/** The on-device half of Lane A. Reads sensors, resolves a zone, and sends
 * nothing anywhere. Safe to run in "Alerts only" mode, which is the point. */
export function useDeviceZone(twin: TwinVenue | null, enabled: boolean): DeviceZone {
  const [device, setDevice] = useState<DeviceZone>(IDLE_DEVICE);
  const accelSamples = useRef<number[]>([]);
  const lastFix = useRef<{ point: [number, number]; ts: number } | null>(null);

  useEffect(() => {
    if (!enabled || !twin) {
      setDevice(IDLE_DEVICE);
      return;
    }

    let cancelled = false;
    let locationSub: Location.LocationSubscription | null = null;
    let accelSub: { remove: () => void } | null = null;
    let motionTimer: ReturnType<typeof setInterval> | null = null;

    async function start() {
      const { status } = await Location.requestForegroundPermissionsAsync();
      if (cancelled) return;
      if (status !== "granted") {
        setDevice({ ...IDLE_DEVICE, error: "Location permission denied" });
        return;
      }

      Accelerometer.setUpdateInterval(1000 / ACCEL_SAMPLE_HZ);
      accelSub = Accelerometer.addListener(({ x, y, z }) => {
        const samples = accelSamples.current;
        samples.push(Math.hypot(x, y, z));
        if (samples.length > MOTION_WINDOW_SIZE) samples.shift();
      });

      // Classified on a timer rather than per-sample: 20 Hz of setState would
      // re-render the whole tree twenty times a second to move a word.
      motionTimer = setInterval(() => {
        if (cancelled) return;
        const motionState = classifyMotion(accelSamples.current);
        setDevice((d) => (d.motionState === motionState ? d : { ...d, motionState }));
      }, 1000);

      locationSub = await Location.watchPositionAsync(
        { accuracy: Location.Accuracy.Balanced, timeInterval: 4000, distanceInterval: 15 },
        (fix) => {
          if (cancelled || !twin) return;
          const point: [number, number] = [fix.coords.longitude, fix.coords.latitude];
          const ts = fix.timestamp;
          const zone = resolveZone(point, twin.zones);

          let speedBucket: SpeedBucket | null = null;
          const prev = lastFix.current;
          if (prev) {
            const dtSeconds = (ts - prev.ts) / 1000;
            if (dtSeconds > 0) speedBucket = nearestSpeedBucket(haversineM(prev.point, point) / dtSeconds);
          }
          lastFix.current = { point, ts };

          setDevice((d) => ({
            ...d,
            zoneId: zone?.id ?? null,
            speedBucket: speedBucket ?? d.speedBucket,
            located: true,
            error: null,
          }));
        },
      );
    }

    start();

    return () => {
      cancelled = true;
      locationSub?.remove();
      accelSub?.remove();
      if (motionTimer) clearInterval(motionTimer);
      accelSamples.current = [];
      lastFix.current = null;
    };
  }, [enabled, twin]);

  return device;
}

// ---------------------------------------------------------------------------
// Below the boundary — what leaves the phone, and only with consent
// ---------------------------------------------------------------------------

export interface MeshReporterStatus {
  active: boolean;
  lastReportAt: Date | null;
  error: string | null;
}

const IDLE_REPORTER: MeshReporterStatus = { active: false, lastReportAt: null, error: null };

/** Posts what `useDeviceZone` worked out, on the real report cadence, for as
 * long as `enabled` is true. Stopping forgets the ephemeral id, so the next
 * start looks like a phone that was switched off and on again. */
export function useMeshReporter(device: DeviceZone, enabled: boolean): MeshReporterStatus {
  const [status, setStatus] = useState<MeshReporterStatus>(IDLE_REPORTER);
  const ephemeralId = useRef<string>(randomEphemeralId());
  const idExpiresAt = useRef<number>(Date.now() + ID_ROTATION_MS);
  // The timer reads the newest reading through a ref rather than closing over
  // it, so a 12 s interval does not need tearing down and rebuilding every
  // time the person takes a step.
  const latest = useRef(device);
  latest.current = device;

  useEffect(() => {
    if (!enabled) {
      setStatus(IDLE_REPORTER);
      return;
    }
    let cancelled = false;
    ephemeralId.current = randomEphemeralId();
    idExpiresAt.current = Date.now() + ID_ROTATION_MS;
    setStatus({ ...IDLE_REPORTER, active: true });

    const timer = setInterval(() => {
      const { zoneId, motionState, speedBucket } = latest.current;
      if (!zoneId) return; // outside every zone -- nothing to report, same as a real phone

      if (Date.now() >= idExpiresAt.current) {
        ephemeralId.current = randomEphemeralId();
        idExpiresAt.current = Date.now() + ID_ROTATION_MS;
      }

      const report: MeshReport = {
        zone_id: zoneId,
        motion_state: motionState ?? "walking",
        speed_bucket: speedBucket,
        ephemeral_id: ephemeralId.current,
        ts: new Date().toISOString(),
      };

      api
        .postMeshReports([report])
        .then(() => {
          if (!cancelled) setStatus({ active: true, lastReportAt: new Date(), error: null });
        })
        .catch((e) => {
          // A failed upload is not worth telling a visitor about — they did
          // not ask to be a sensor. It is kept for the Privacy screen, which
          // is where someone who cares would look.
          if (!cancelled) setStatus((s) => ({ ...s, error: String(e) }));
        });
    }, REPORT_INTERVAL_MS);

    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [enabled]);

  return status;
}
