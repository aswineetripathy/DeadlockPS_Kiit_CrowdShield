import { useEffect, useState } from "react";
import { api } from "../lib/api";
import type { PrivacyStatus } from "../types";

const POLL_MS = 3000;

const NEVER_COLLECT = [
  "GPS coordinates — the phone resolves its own zone on-device; no lat/lng field exists anywhere in the schema",
  "Device identifiers — ephemeral IDs only, rotated every 15 minutes, used solely for one aggregation window's dedupe",
  "Camera imagery — frames are processed in memory at the edge and discarded; only numeric counts and flow fields leave the camera",
  "Faces or biometrics — no face-detection or re-identification model exists anywhere in this codebase, not merely disabled",
  "Individual movement history — nothing here tracks a specific person across zones or across time",
];

const COLLECT = [
  "Which zone a phone is in, from on-device point-in-polygon — not a coordinate",
  "A coarse three-state motion class (still / walking / jostling) from accelerometer variance",
  "A per-camera numeric count and optical-flow field — density and velocity, never an image",
  "Aggregate, differentially-private zone counts — never an individual's presence",
];

/** PRD §9.2 — "a product feature, not a settings page." An operator (and a
 * judge) can watch, in real time, that no personal data exists in the
 * system: this pulls the same `/v1/privacy/status` the k-anonymity gate
 * itself produces (app/mesh.py::MeshAdapter.status), not a claim in a
 * document. Never cut (PRD §13 Phase 4 cut-line). */
export function PrivacyView() {
  const [status, setStatus] = useState<PrivacyStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let cancelled = false;
    function poll() {
      api
        .getPrivacyStatus()
        .then((s) => {
          if (cancelled) return;
          setStatus(s);
          setError(null);
        })
        .catch((e) => !cancelled && setError(String(e)));
    }
    poll();
    const id = setInterval(poll, POLL_MS);
    return () => {
      cancelled = true;
      clearInterval(id);
    };
  }, []);

  // Laplace mechanism, sensitivity 1: sigma = sqrt(2)/epsilon (PRD §5.5).
  const noiseSigma = status ? (Math.sqrt(2) / status.dp_epsilon).toFixed(2) : "—";

  return (
    <div className="mx-auto max-w-4xl overflow-y-auto p-6">
      <h1 className="mb-1 text-lg font-semibold text-white/90">Privacy</h1>
      <p className="mb-6 text-sm text-white/50">
        Live evidence of what this system is doing, not a policy document. Every number below comes from the same
        code path every mesh observation goes through.
      </p>

      {error && <div className="mb-4 rounded border border-red-500/30 bg-red-500/10 px-3 py-2 text-sm text-red-300">{error}</div>}

      <div className="mb-6 grid grid-cols-3 gap-3">
        <StatTile label="k-anonymity threshold" value={status ? `k = ${status.k_anonymity}` : "—"} hint="min. distinct reporters to publish" />
        <StatTile label="Differential privacy" value={status ? `ε = ${status.dp_epsilon}` : "—"} hint={`Laplace noise σ ≈ ${noiseSigma} persons`} />
        <StatTile
          label="Currently suppressed"
          value={status ? `${status.suppressed_zones.length} zone${status.suppressed_zones.length === 1 ? "" : "s"}` : "—"}
          hint="below k this window"
        />
      </div>

      <div className="mb-6 grid grid-cols-2 gap-4">
        <div className="rounded border border-white/10 p-3">
          <div className="mb-2 text-[11px] font-medium uppercase tracking-wide text-white/40">
            Reporting ({status?.reporting_zones.length ?? 0})
          </div>
          <div className="flex flex-wrap gap-1.5">
            {status?.reporting_zones.map((z) => (
              <span key={z} className="rounded bg-[#3ddc84]/15 px-1.5 py-0.5 font-mono text-[11px] text-[#3ddc84]">
                {z}
              </span>
            ))}
            {status && status.reporting_zones.length === 0 && <span className="text-xs text-white/30">none this window</span>}
          </div>
        </div>
        <div className="rounded border border-white/10 p-3">
          <div className="mb-2 text-[11px] font-medium uppercase tracking-wide text-white/40">
            Suppressed — below k ({status?.suppressed_zones.length ?? 0})
          </div>
          <div className="flex flex-wrap gap-1.5">
            {status?.suppressed_zones.map((z) => (
              <span key={z} className="rounded bg-white/10 px-1.5 py-0.5 font-mono text-[11px] text-white/50">
                {z}
              </span>
            ))}
            {status && status.suppressed_zones.length === 0 && <span className="text-xs text-white/30">none — every zone has k reporters</span>}
          </div>
        </div>
      </div>

      <div className="mb-4 rounded border border-white/10 p-3 text-xs text-white/50">
        <span className="font-mono text-white/70">{status?.distinct_reporters ?? "—"}</span> distinct mesh reporters
        counted this aggregation window, before extrapolation and DP noise.
      </div>

      <div className="grid grid-cols-2 gap-4">
        <div>
          <div className="mb-2 text-[11px] font-medium uppercase tracking-wide text-[#3ddc84]">What we collect</div>
          <ul className="flex flex-col gap-2 text-xs text-white/60">
            {COLLECT.map((item) => (
              <li key={item} className="flex gap-2">
                <span className="text-[#3ddc84]">✓</span>
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
        <div>
          <div className="mb-2 text-[11px] font-medium uppercase tracking-wide text-[#eb5757]">What we never collect</div>
          <ul className="flex flex-col gap-2 text-xs text-white/60">
            {NEVER_COLLECT.map((item) => (
              <li key={item} className="flex gap-2">
                <span className="text-[#eb5757]">✕</span>
                <span>{item}</span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}

function StatTile({ label, value, hint }: { label: string; value: string; hint: string }) {
  return (
    <div className="rounded border border-white/10 p-3">
      <div className="text-[11px] uppercase tracking-wide text-white/40">{label}</div>
      <div className="font-mono text-xl tabular-nums text-white/90">{value}</div>
      <div className="text-[11px] text-white/40">{hint}</div>
    </div>
  );
}
