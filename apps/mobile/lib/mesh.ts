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

export interface MeshReporterStatus {
  active: boolean;
  zoneId: string | null;
  motionState: MotionState | null;
  lastReportAt: Date | null;
  error: string | null;
}

const IDLE_STATUS: MeshReporterStatus = {
  active: false,
  zoneId: null,
  motionState: null,
  lastReportAt: null,
  error: null,
};

/** Runs the pipeline above for as long as `enabled` is true, posting to
 * `POST /v1/mesh/reports` on the real report cadence. Returns status for the
 * UI only — nothing sensor-derived is exposed beyond what's already safe to
 * show the phone's own owner (which zone, how they're moving). Stopping
 * (enabled=false, or unmount) tears down both sensor subscriptions and
 * forgets everything: the next start begins with a fresh ephemeral_id, same
 * as a phone that was switched off and back on. */
export function useMeshReporter(twin: TwinVenue | null, enabled: boolean): MeshReporterStatus {
  const [status, setStatus] = useState<MeshReporterStatus>(IDLE_STATUS);

  const accelSamples = useRef<number[]>([]);
  const lastFix = useRef<{ point: [number, number]; ts: number } | null>(null);
  const currentZoneId = useRef<string | null>(null);
  const currentSpeedBucket = useRef<SpeedBucket>("stationary");
  const ephemeralId = useRef<string>(randomEphemeralId());
  const idExpiresAt = useRef<number>(Date.now() + ID_ROTATION_MS);

  useEffect(() => {
    if (!enabled || !twin) {
      setStatus(IDLE_STATUS);
      return;
    }

    let cancelled = false;
    let locationSub: Location.LocationSubscription | null = null;
    let accelSub: { remove: () => void } | null = null;
    let reportTimer: ReturnType<typeof setInterval> | null = null;

    async function start() {
      const { status: permission } = await Location.requestForegroundPermissionsAsync();
      if (cancelled) return;
      if (permission !== "granted") {
        setStatus({ ...IDLE_STATUS, error: "Location permission denied" });
        return;
      }

      Accelerometer.setUpdateInterval(1000 / ACCEL_SAMPLE_HZ);
      accelSub = Accelerometer.addListener(({ x, y, z }) => {
        const magnitude = Math.hypot(x, y, z);
        const samples = accelSamples.current;
        samples.push(magnitude);
        if (samples.length > MOTION_WINDOW_SIZE) samples.shift();
      });

      locationSub = await Location.watchPositionAsync(
        { accuracy: Location.Accuracy.Balanced, timeInterval: 4000, distanceInterval: 15 },
        (fix) => {
          if (cancelled || !twin) return;
          const point: [number, number] = [fix.coords.longitude, fix.coords.latitude];
          const ts = fix.timestamp;
          const zone = resolveZone(point, twin.zones);
          currentZoneId.current = zone?.id ?? null;

          const prev = lastFix.current;
          if (prev && zone) {
            const dtSeconds = (ts - prev.ts) / 1000;
            if (dtSeconds > 0) {
              currentSpeedBucket.current = nearestSpeedBucket(haversineM(prev.point, point) / dtSeconds);
            }
          }
          lastFix.current = { point, ts };
          setStatus((s) => ({ ...s, active: true, zoneId: zone?.id ?? null, error: null }));
        },
      );

      setStatus((s) => ({ ...s, active: true, error: null }));

      reportTimer = setInterval(() => {
        const zoneId = currentZoneId.current;
        if (!zoneId) return; // outside every zone -- nothing to report, same as a real phone

        if (Date.now() >= idExpiresAt.current) {
          ephemeralId.current = randomEphemeralId();
          idExpiresAt.current = Date.now() + ID_ROTATION_MS;
        }

        const motionState = classifyMotion(accelSamples.current);
        const report: MeshReport = {
          zone_id: zoneId,
          motion_state: motionState,
          speed_bucket: currentSpeedBucket.current,
          ephemeral_id: ephemeralId.current,
          ts: new Date().toISOString(),
        };

        api
          .postMeshReports([report])
          .then(() => {
            if (!cancelled) setStatus((s) => ({ ...s, motionState, lastReportAt: new Date(), error: null }));
          })
          .catch((e) => {
            if (!cancelled) setStatus((s) => ({ ...s, error: String(e) }));
          });
      }, REPORT_INTERVAL_MS);
    }

    start();

    return () => {
      cancelled = true;
      locationSub?.remove();
      accelSub?.remove();
      if (reportTimer) clearInterval(reportTimer);
      accelSamples.current = [];
      lastFix.current = null;
      currentZoneId.current = null;
    };
  }, [enabled, twin]);

  return status;
}
