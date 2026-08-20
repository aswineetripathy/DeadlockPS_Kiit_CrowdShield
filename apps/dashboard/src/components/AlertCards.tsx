import { useState } from "react";
import { api } from "../lib/api";
import { DRIVER_LABEL, formatTtc, LEVEL_COLOR, LEVEL_ICON } from "../lib/risk";
import type { Alert, TwinVenue } from "../types";

interface Props {
  alerts: Alert[];
  twin: TwinVenue;
  onSelectZone: (zoneId: string) => void;
}

/** PRD §9.1 task 4.5 — open alerts, worst first, slide in as they open
 * (index.css's `.animate-slide-in`) and never cover the map (§9.3
 * principle 5: they live in their own strip, not a modal).
 *
 * "Dismiss" isn't a real action in this system, on purpose — only the risk
 * actually falling closes an alert (app/alerting.py's hysteresis), so there
 * is no button here that hides a live crush from the board. "Acknowledge"
 * is the real, persisted action: an operator confirming they've seen it,
 * written to the audit ledger (PRD §11.5) via `PATCH /v1/alerts/{id}`. */
export function AlertCards({ alerts, twin, onSelectZone }: Props) {
  const [acking, setAcking] = useState<string | null>(null);
  if (alerts.length === 0) return null;
  const names = Object.fromEntries(twin.zones.map((z) => [z.id, z.name]));

  async function acknowledge(id: string) {
    setAcking(id);
    try {
      await api.acknowledgeAlert(id);
    } finally {
      setAcking(null);
    }
  }

  return (
    <div className="flex flex-col gap-px border-b border-white/10 bg-[#0e141b]">
      {alerts.map((alert) => {
        const color = LEVEL_COLOR[alert.level];
        const drivers = Object.entries(alert.drivers)
          .filter(([, share]) => share >= 0.05)
          .sort((a, b) => b[1] - a[1]);
        const isCritical = alert.level === "red" || alert.level === "critical";
        return (
          <div
            key={alert.id}
            className="animate-slide-in flex flex-wrap items-center gap-x-5 gap-y-1.5 px-4 py-2"
            style={{ background: `${color}${isCritical ? "1f" : "14"}`, borderLeft: `3px solid ${color}` }}
          >
            <button
              onClick={() => onSelectZone(alert.zone_id)}
              className="text-left text-sm font-semibold tracking-tight hover:underline"
              style={{ color }}
            >
              <span aria-hidden="true">{LEVEL_ICON[alert.level]}</span> {alert.zone_id} {names[alert.zone_id] ?? ""} —{" "}
              {alert.level.toUpperCase()} {Math.round(alert.crs)}
            </button>
            <span className="font-mono text-xs text-white/70">
              {alert.basis === "forecast" ? "forecast · " : ""}
              risk onset in {formatTtc(alert.ttc_min)}
            </span>
            <span className="flex flex-wrap items-center gap-2 text-[11px] text-white/50">
              {drivers.map(([factor, share]) => (
                <span key={factor} className="rounded bg-white/5 px-1.5 py-0.5">
                  {DRIVER_LABEL[factor] ?? factor} {Math.round(share * 100)}%
                </span>
              ))}
            </span>
            <span className="font-mono text-[11px] text-white/40">
              corroborated by {alert.corroborated_by.join(" + ")} · confidence {Math.round(alert.confidence * 100)}%
            </span>
            <div className="ml-auto flex items-center gap-2">
              {alert.state === "acknowledged" ? (
                <span className="rounded bg-white/5 px-2 py-0.5 text-[11px] text-white/50">✓ acknowledged</span>
              ) : (
                <button
                  onClick={() => acknowledge(alert.id)}
                  disabled={acking === alert.id}
                  className="rounded border border-white/15 px-2 py-0.5 text-[11px] text-white/70 transition hover:border-white/30 hover:text-white disabled:opacity-50"
                >
                  {acking === alert.id ? "…" : "Acknowledge"}
                </button>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}
