import { DRIVER_LABEL, formatTtc, LEVEL_COLOR } from "../lib/risk";
import type { Alert, TwinVenue } from "../types";

interface Props {
  alerts: Alert[];
  twin: TwinVenue;
}

/** Open alerts, worst first — the score the gate fired on, how long there is
 * to act, and what is driving it.
 *
 * The decomposition is not decoration. An operator who is shown a red square
 * and a number has to decide whether to trust it; one who is shown
 * "turbulence 42%, compression 13%" can check it against what they know about
 * that corridor. It is also what makes an automated recommendation reviewable
 * after the fact, which matters when the decision it influenced was a
 * public-safety one. Phase 4 gives this its proper place in the control room;
 * this is the honest minimum.
 */
export function AlertBanner({ alerts, twin }: Props) {
  if (alerts.length === 0) return null;
  const names = Object.fromEntries(twin.zones.map((z) => [z.id, z.name]));

  return (
    <div className="flex flex-col gap-px border-b border-white/10 bg-[#0e141b]">
      {alerts.map((alert) => {
        const color = LEVEL_COLOR[alert.level];
        const drivers = Object.entries(alert.drivers)
          .filter(([, share]) => share >= 0.05)
          .sort((a, b) => b[1] - a[1]);
        return (
          <div
            key={alert.id}
            className="flex flex-wrap items-center gap-x-5 gap-y-1 px-4 py-2"
            style={{ background: `${color}14`, borderLeft: `3px solid ${color}` }}
          >
            <span className="text-sm font-semibold tracking-tight" style={{ color }}>
              ⚠ {alert.zone_id} {names[alert.zone_id] ?? ""} — {alert.level.toUpperCase()} {Math.round(alert.crs)}
            </span>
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
            <span className="ml-auto font-mono text-[11px] text-white/40">
              corroborated by {alert.corroborated_by.join(" + ")} · confidence{" "}
              {Math.round(alert.confidence * 100)}%
              {alert.state === "acknowledged" ? " · ack" : ""}
            </span>
          </div>
        );
      })}
    </div>
  );
}
