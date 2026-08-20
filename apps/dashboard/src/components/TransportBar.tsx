import { useState, type SyntheticEvent } from "react";
import { api } from "../lib/api";
import type { SimMessage } from "../types";

const SPEEDS = [1, 2, 4, 8, 16];

function fmtClock(tMin: number): string {
  const m = Math.floor(tMin);
  const s = Math.round((tMin - m) * 60);
  return `${String(m).padStart(2, "0")}:${String(s).padStart(2, "0")}`;
}

export function TransportBar({ sim, onSeek }: { sim: SimMessage | null; onSeek?: (t: number | null) => void }) {
  const [seeking, setSeeking] = useState<number | null>(null);
  const [pending, setPending] = useState(false);
  const running = sim?.state === "running";
  const tMin = seeking ?? sim?.t_min ?? 0;
  const durationMin = sim?.duration_min || 45;

  function commitSeek(e: SyntheticEvent<HTMLInputElement>) {
    const v = parseFloat(e.currentTarget.value);
    setPending(true);
    onSeek?.(v);
    api.simSeek(v).finally(() => {
      setSeeking(null);
      setPending(false);
      onSeek?.(null);
    });
  }

  return (
    <div className="flex items-center gap-4 border-t border-white/10 bg-[#0e141b] px-4 py-3">
      <button
        onClick={() => (running ? api.simPause() : api.simStart())}
        className="flex h-9 w-9 items-center justify-center rounded-full bg-[#3ddc84] text-[#0b1016] transition hover:brightness-110"
        aria-label={running ? "Pause" : "Play"}
      >
        {running ? "⏸" : "▶"}
      </button>

      <button
        onClick={() => api.simReset()}
        className="rounded px-2 py-1 text-xs text-white/60 transition hover:bg-white/10 hover:text-white"
      >
        ↺ Reset
      </button>

      <span className="w-24 shrink-0 font-mono text-sm tabular-nums text-white/80">
        {fmtClock(tMin)} <span className="text-white/40">/ {fmtClock(durationMin)}</span>
        {pending && <span className="block text-[10px] text-[#f2c94c]">seeking…</span>}
      </span>

      <input
        type="range"
        min={0}
        max={durationMin}
        step={0.1}
        value={tMin}
        onChange={(e) => setSeeking(parseFloat(e.target.value))}
        onMouseUp={commitSeek}
        onTouchEnd={commitSeek}
        onKeyUp={commitSeek}
        disabled={pending}
        className="h-1.5 flex-1 cursor-pointer accent-[#3ddc84] disabled:cursor-wait disabled:opacity-50"
      />

      <div className="flex shrink-0 items-center gap-1 rounded bg-white/5 p-0.5">
        {SPEEDS.map((s) => (
          <button
            key={s}
            onClick={() => api.simSpeed(s)}
            className={`rounded px-2 py-1 text-xs transition ${
              sim?.speed === s ? "bg-[#3ddc84] text-[#0b1016]" : "text-white/60 hover:text-white"
            }`}
          >
            {s}×
          </button>
        ))}
      </div>

      <span className="shrink-0 truncate text-xs text-white/40">{sim?.scenario ?? "—"}</span>
    </div>
  );
}
