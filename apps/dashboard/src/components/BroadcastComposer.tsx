import { useState } from "react";
import { api } from "../lib/api";
import type { AIStatus, BroadcastDraft, TwinVenue } from "../types";

const LANGUAGE_NAMES: Record<string, string> = {
  en: "English",
  hi: "हिन्दी Hindi",
  or: "ଓଡ଼ିଆ Odia",
  bn: "বাংলা Bengali",
  ta: "தமிழ் Tamil",
  te: "తెలుగు Telugu",
  mr: "मराठी Marathi",
  kn: "ಕನ್ನಡ Kannada",
};

const CHANNELS = [
  { key: "languages", label: "Announcement" },
  { key: "sms_short", label: "SMS / IVR" },
  { key: "pa_script", label: "PA script" },
] as const;

interface Props {
  twin: TwinVenue;
  status: AIStatus | null;
  zoneId: string;
  operator: string;
  onClose: () => void;
  onSent: () => void;
}

/** PRD §8.2, task 6.6 — generate an announcement in eight languages, and put
 * a person between it and forty thousand people.
 *
 * The approval step is not ceremony. An announcement during a crowd incident
 * is one of the few sentences that can injure someone: name the danger and
 * you have told a packed venue to move at once, in a direction nobody chose.
 * So generation and sending are separate calls, the operator sees every
 * language before anything goes out, and the English text stays editable —
 * whatever they approve is exactly what is sent.
 *
 * Three channels because they are genuinely different registers, not one
 * string reformatted: a PA script has to survive a bad speaker, and an SMS
 * has 160 characters. */
export function BroadcastComposer({ twin, status, zoneId, operator, onClose, onSent }: Props) {
  const [intent, setIntent] = useState("");
  const [severity, setSeverity] = useState<"info" | "advisory" | "urgent">("advisory");
  const [draft, setDraft] = useState<BroadcastDraft | null>(null);
  const [channel, setChannel] = useState<(typeof CHANNELS)[number]["key"]>("languages");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [confirming, setConfirming] = useState(false);

  const zoneName = twin.zones.find((z) => z.id === zoneId)?.name ?? zoneId;
  const unavailable = status !== null && !status.available;

  async function generate() {
    if (!intent.trim()) return;
    setBusy(true);
    setError(null);
    try {
      setDraft(await api.draftBroadcast({ zone_ids: [zoneId], intent: intent.trim(), severity }));
    } catch (e) {
      setError(String(e));
    } finally {
      setBusy(false);
    }
  }

  async function send() {
    if (!draft) return;
    if (!confirming) {
      setConfirming(true);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      await api.sendBroadcast({
        zone_ids: [zoneId],
        severity: draft.severity,
        languages: draft.languages,
        sms_short: draft.sms_short,
        pa_script: draft.pa_script,
        approved_by: operator,
      });
      onSent();
      onClose();
    } catch (e) {
      setError(String(e));
      setConfirming(false);
    } finally {
      setBusy(false);
    }
  }

  const shown = draft ? draft[channel] : {};

  return (
    <div className="flex h-full flex-col overflow-y-auto p-4">
      <div className="mb-3 flex shrink-0 items-center gap-3">
        <div>
          <div className="text-sm font-semibold text-white/90">Broadcast · {zoneName}</div>
          <div className="text-[11px] text-white/40">
            Generated in {status?.languages.length ?? 8} languages. Nothing sends until you approve it.
          </div>
        </div>
        <button onClick={onClose} className="ml-auto rounded px-2 py-1 text-xs text-white/40 transition hover:bg-white/5 hover:text-white/80">
          ✕ close
        </button>
      </div>

      {unavailable ? (
        <p className="rounded border border-[#f2c94c]/30 bg-[#f2c94c]/5 px-3 py-2 text-[12px] leading-snug text-[#f2c94c]">
          Announcement generation needs the AI layer, which is not configured on the server. {status?.reason}.
        </p>
      ) : (
        <>
          <div className="mb-3 flex shrink-0 flex-wrap items-end gap-2">
            <label className="flex min-w-[16rem] flex-1 flex-col gap-1 text-[10px] uppercase tracking-wide text-white/40">
              What should people do?
              <input
                value={intent}
                onChange={(e) => setIntent(e.target.value)}
                onKeyDown={(e) => e.key === "Enter" && generate()}
                placeholder="move toward the Assembly Ground gate"
                className="rounded border border-white/15 bg-[#0b1016] px-2 py-1.5 text-[13px] normal-case tracking-normal text-white/90 placeholder:text-white/25"
              />
            </label>
            <label className="flex flex-col gap-1 text-[10px] uppercase tracking-wide text-white/40">
              Severity
              <select
                value={severity}
                onChange={(e) => setSeverity(e.target.value as typeof severity)}
                className="rounded border border-white/15 bg-[#0b1016] px-2 py-1.5 text-[13px] normal-case tracking-normal text-white/90"
              >
                <option value="info">info</option>
                <option value="advisory">advisory</option>
                <option value="urgent">urgent</option>
              </select>
            </label>
            <button
              onClick={generate}
              disabled={busy || !intent.trim()}
              className="rounded bg-[#56ccf2]/15 px-3 py-1.5 text-[13px] font-medium text-[#56ccf2] transition hover:bg-[#56ccf2]/25 disabled:opacity-40"
            >
              {busy && !draft ? "Writing…" : "Generate"}
            </button>
          </div>

          {error && <p className="mb-2 text-[11px] text-[#eb5757]">{error}</p>}

          {draft && (
            <>
              <div className="mb-2 flex shrink-0 items-center gap-2">
                {CHANNELS.map((c) => (
                  <button
                    key={c.key}
                    onClick={() => setChannel(c.key)}
                    className={`rounded px-2 py-1 text-[11px] transition ${
                      channel === c.key ? "bg-white/10 text-white/90" : "text-white/45 hover:bg-white/5"
                    }`}
                  >
                    {c.label}
                  </button>
                ))}
                <span className="ml-auto font-mono text-[10px] text-white/30">severity {draft.severity}</span>
              </div>

              {draft.rationale && (
                <p className="mb-2 shrink-0 text-[11px] leading-snug text-white/40">{draft.rationale}</p>
              )}

              <div className="mb-3 grid gap-1.5 sm:grid-cols-2">
                {Object.entries(shown).map(([code, text]) => (
                  <div key={code} className="rounded border border-white/10 bg-white/[0.02] px-2.5 py-2">
                    <div className="mb-1 flex items-center gap-2 text-[10px] uppercase tracking-wide text-white/35">
                      {LANGUAGE_NAMES[code] ?? code}
                      {channel === "sms_short" && (
                        <span className={`ml-auto font-mono ${text.length > 160 ? "text-[#eb5757]" : "text-white/25"}`}>
                          {text.length}/160
                        </span>
                      )}
                    </div>
                    {code === "en" && channel === "languages" ? (
                      // The operator's own language stays editable: whatever
                      // they approve is exactly what is sent.
                      <textarea
                        value={text}
                        onChange={(e) => setDraft({ ...draft, languages: { ...draft.languages, en: e.target.value } })}
                        rows={2}
                        className="w-full resize-none rounded bg-transparent text-[13px] leading-snug text-white/90 outline-none"
                      />
                    ) : (
                      <div className="text-[13px] leading-snug text-white/85">{text}</div>
                    )}
                  </div>
                ))}
              </div>

              <div className="flex shrink-0 items-center gap-2">
                <button
                  onClick={send}
                  disabled={busy}
                  className={`rounded px-3 py-1.5 text-[13px] font-medium transition disabled:opacity-50 ${
                    confirming ? "bg-[#eb5757] text-white" : "bg-[#3ddc84]/15 text-[#3ddc84] hover:bg-[#3ddc84]/25"
                  }`}
                >
                  {busy ? "Sending…" : confirming ? `Confirm — send as ${operator}` : "✓ Approve & send"}
                </button>
                {confirming && (
                  <button onClick={() => setConfirming(false)} className="text-[12px] text-white/40 hover:text-white/70">
                    cancel
                  </button>
                )}
                <button onClick={generate} disabled={busy} className="ml-auto text-[11px] text-white/40 hover:text-white/70">
                  ↻ rewrite
                </button>
              </div>
            </>
          )}
        </>
      )}
    </div>
  );
}
