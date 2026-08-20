import { useCallback, useEffect, useRef, useState } from "react";
import { api } from "../lib/api";
import { readSSE } from "../lib/sse";
import { listen, speak, stopSpeaking, voiceSupport, type Listener } from "../lib/voice";
import type { AIStatus, CopilotProposal } from "../types";

interface Turn {
  role: "user" | "assistant";
  content: string;
}

interface TraceEntry {
  id: string;
  name: string;
  input?: Record<string, unknown>;
  result?: string;
}

interface Props {
  status: AIStatus | null;
  selectedZoneId: string | null;
  operator: string;
  onApproved: (proposal: CopilotProposal) => void;
}

/** PRD §8.1 and §9.1's copilot panel — tasks 6.4 and 6.5.
 *
 * Three things on screen, and the middle one is the point.
 *
 * **The answer**, streamed, and read aloud if the operator asked for voice.
 *
 * **The tool-call trace.** PRD §17 lists "copilot hallucinates metrics" as
 * risk R6, and its mitigation is two-part: the system prompt forbids stating
 * a number it has not fetched, *and* the fetching is rendered. An audience
 * watching `get_zone_state(Z05)` appear before "the East Corridor is at 76"
 * is watching the model read real state. That visible trace is a trust
 * feature, not debug output, which is why it is styled rather than hidden.
 *
 * **Proposals.** The copilot cannot open a gate, send a marshal or address a
 * crowd. Its state-changing tools return a proposal carrying the exact
 * request an Approve click will send, and this is where that click lives.
 *
 * Collapsed by default: PRD §9.3's first principle is one number and one
 * action, everything else progressive disclosure. During an incident the risk
 * board and the ranked interventions are what an operator needs; the copilot
 * is what they open when they want to ask something. */
export function CopilotPanel({ status, selectedZoneId, operator, onApproved }: Props) {
  const [open, setOpen] = useState(false);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [streaming, setStreaming] = useState("");
  const [trace, setTrace] = useState<TraceEntry[]>([]);
  const [proposals, setProposals] = useState<CopilotProposal[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [heard, setHeard] = useState("");
  const [speakReplies, setSpeakReplies] = useState(false);
  const listenerRef = useRef<Listener | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const support = voiceSupport();

  useEffect(() => {
    scrollRef.current?.scrollTo({ top: scrollRef.current.scrollHeight });
  }, [turns, streaming, trace, proposals]);

  useEffect(() => () => abortRef.current?.abort(), []);

  const ask = useCallback(
    async (message: string) => {
      const text = message.trim();
      if (!text || busy) return;
      setInput("");
      setHeard("");
      setError(null);
      setTrace([]);
      setProposals([]);
      setStreaming("");
      setBusy(true);
      const history = turns.map((t) => ({ role: t.role, content: t.content }));
      setTurns((prev) => [...prev, { role: "user", content: text }]);

      const controller = new AbortController();
      abortRef.current = controller;
      let answer = "";
      try {
        const response = await api.copilotMessage(
          { message: text, zone_id: selectedZoneId, history },
          controller.signal,
        );
        if (!response.ok) throw new Error(`${response.status} ${await response.text()}`);

        for await (const frame of readSSE(response, controller.signal)) {
          const data = JSON.parse(frame.data);
          if (frame.event === "text") {
            answer += data.delta;
            setStreaming(answer);
          } else if (frame.event === "tool_use") {
            setTrace((prev) => [...prev, { id: data.id, name: data.name, input: data.input }]);
          } else if (frame.event === "tool_result") {
            setTrace((prev) => prev.map((e) => (e.id === data.id ? { ...e, result: data.result } : e)));
          } else if (frame.event === "proposal") {
            setProposals((prev) => [...prev, data as CopilotProposal]);
          } else if (frame.event === "error") {
            setError(data.message);
          }
        }
      } catch (e) {
        if (!controller.signal.aborted) setError(String(e));
      } finally {
        setBusy(false);
        setStreaming("");
        abortRef.current = null;
        if (answer) {
          setTurns((prev) => [...prev, { role: "assistant", content: answer }]);
          if (speakReplies) speak(answer);
        }
      }
    },
    [busy, selectedZoneId, speakReplies, turns],
  );

  function pressToTalk() {
    stopSpeaking();
    setError(null);
    listenerRef.current = listen({
      onPartial: setHeard,
      onFinal: (text) => {
        setHeard("");
        void ask(text);
      },
      onError: (message) => setError(`Microphone: ${message}`),
    });
    if (!listenerRef.current) setError("This browser has no speech recognition. Type instead.");
  }

  function releaseToTalk() {
    listenerRef.current?.stop();
    listenerRef.current = null;
  }

  const unavailable = status !== null && !status.available;

  return (
    <div className="flex shrink-0 flex-col border-t border-white/10" style={open ? { maxHeight: "55%" } : undefined}>
      <button
        onClick={() => setOpen((v) => !v)}
        className="flex shrink-0 items-center gap-2 px-4 py-2 text-left transition hover:bg-white/5"
      >
        <span className="text-xs font-medium uppercase tracking-wide text-white/40">Copilot</span>
        {unavailable && <span className="font-mono text-[10px] text-[#f2c94c]">not configured</span>}
        {status?.available && (
          // Which model is answering is not a detail during a demo: an
          // operator (or a judge) should be able to see it without reading a
          // config file.
          <span className="truncate font-mono text-[10px] text-white/25" title={`${status.provider} · ${status.model}`}>
            {status.model}
          </span>
        )}
        {busy && <span className="font-mono text-[10px] text-[#56ccf2]">thinking…</span>}
        <span className="ml-auto text-white/30">{open ? "▾" : "▸"}</span>
      </button>

      {open && (
        <>
          <div ref={scrollRef} className="min-h-0 flex-1 overflow-y-auto px-4 pb-2">
            {unavailable && (
              <p className="rounded border border-[#f2c94c]/30 bg-[#f2c94c]/5 px-2.5 py-2 text-[11px] leading-snug text-[#f2c94c]">
                The AI layer is not configured on the server. {status?.reason}. Everything else on this screen — risk,
                alerts, interventions, routing — is unaffected.
              </p>
            )}
            {!unavailable && turns.length === 0 && !busy && (
              <p className="py-2 text-[11px] leading-snug text-white/30">
                Ask about a zone, or what to do about one. Every number in the answer is fetched with a tool, and you
                will see it fetched. Nothing here can act without your approval.
              </p>
            )}

            {turns.map((turn, i) => (
              <div key={i} className={`mb-2 text-[13px] leading-snug ${turn.role === "user" ? "text-white/60" : "text-white/90"}`}>
                {turn.role === "user" && <span className="mr-1.5 font-mono text-[10px] text-white/30">you</span>}
                {turn.content}
              </div>
            ))}

            {trace.length > 0 && (
              <ul className="mb-2 flex flex-col gap-0.5">
                {trace.map((entry) => (
                  <li key={entry.id} className="font-mono text-[10px] leading-snug text-[#56ccf2]/80">
                    <span className="text-[#56ccf2]">⛁ {entry.name}</span>
                    {entry.input && Object.keys(entry.input).length > 0 && (
                      <span className="text-white/35">({summariseInput(entry.input)})</span>
                    )}
                    {entry.result === undefined ? (
                      <span className="text-white/25"> …</span>
                    ) : (
                      <span className="text-white/30"> ✓ {truncate(entry.result, 70)}</span>
                    )}
                  </li>
                ))}
              </ul>
            )}

            {streaming && <div className="mb-2 text-[13px] leading-snug text-white/90">{streaming}</div>}

            {proposals.map((proposal) => (
              <ProposalCard key={proposal.id} proposal={proposal} operator={operator} onApproved={onApproved} />
            ))}

            {error && <p className="mt-1 text-[11px] text-[#eb5757]">{error}</p>}
          </div>

          <div className="flex shrink-0 items-center gap-1.5 border-t border-white/10 px-3 py-2">
            {support.listen && (
              <button
                onMouseDown={pressToTalk}
                onMouseUp={releaseToTalk}
                onMouseLeave={releaseToTalk}
                onTouchStart={pressToTalk}
                onTouchEnd={releaseToTalk}
                disabled={busy || unavailable}
                title="Hold to speak — the microphone is never left open"
                className="shrink-0 rounded border border-white/15 px-2 py-1 text-[11px] text-white/60 transition hover:bg-white/5 active:bg-[#eb5757]/25 active:text-[#eb5757] disabled:opacity-40"
              >
                🎤 hold
              </button>
            )}
            <input
              value={heard || input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => e.key === "Enter" && ask(input)}
              disabled={busy || unavailable}
              placeholder={heard ? "" : "Ask the copilot…"}
              className="min-w-0 flex-1 rounded border border-white/15 bg-[#0b1016] px-2 py-1 text-[12px] text-white/90 placeholder:text-white/25 disabled:opacity-40"
            />
            {support.speak && (
              <button
                onClick={() => {
                  setSpeakReplies((v) => !v);
                  stopSpeaking();
                }}
                title="Read replies aloud"
                className={`shrink-0 rounded border px-2 py-1 text-[11px] transition ${
                  speakReplies ? "border-[#3ddc84]/50 bg-[#3ddc84]/15 text-[#3ddc84]" : "border-white/15 text-white/50 hover:bg-white/5"
                }`}
              >
                🔊
              </button>
            )}
          </div>
        </>
      )}
    </div>
  );
}

function ProposalCard({
  proposal,
  operator,
  onApproved,
}: {
  proposal: CopilotProposal;
  operator: string;
  onApproved: (p: CopilotProposal) => void;
}) {
  const [state, setState] = useState<"open" | "confirming" | "busy" | "done" | "failed">("open");
  const [error, setError] = useState<string | null>(null);

  async function approve() {
    if (state === "open") {
      setState("confirming");
      return;
    }
    setState("busy");
    try {
      // A broadcast proposal approves into a *draft*, not a send — PRD §8.2
      // puts an operator between generation and the crowd, and this button
      // is not that operator's last word.
      await api.approveProposal(proposal, proposal.kind === "broadcast" ? {} : { approved_by: operator });
      setState("done");
      onApproved(proposal);
    } catch (e) {
      setError(String(e));
      setState("failed");
    }
  }

  return (
    <div className="mb-2 rounded border border-[#f2c94c]/40 bg-[#f2c94c]/[0.06] px-2.5 py-2">
      <div className="font-mono text-[10px] uppercase tracking-wide text-[#f2c94c]">
        proposal · {proposal.kind} · not yet {proposal.kind === "broadcast" ? "sent" : "dispatched"}
      </div>
      <div className="mt-0.5 text-[12px] leading-snug text-white/90">{proposal.summary}</div>
      <div className="mt-1.5 flex items-center gap-1.5">
        {state === "done" ? (
          <span className="text-[11px] text-[#3ddc84]">
            ✓ {proposal.kind === "broadcast" ? "drafted — review and send it below" : "dispatched"}
          </span>
        ) : (
          <button
            onClick={approve}
            disabled={state === "busy"}
            className={`rounded px-2 py-1 text-[11px] font-medium transition disabled:opacity-50 ${
              state === "confirming" ? "bg-[#eb5757] text-white" : "bg-[#3ddc84]/15 text-[#3ddc84] hover:bg-[#3ddc84]/25"
            }`}
          >
            {state === "busy" ? "…" : state === "confirming" ? `Confirm as ${operator}` : "✓ Approve"}
          </button>
        )}
        {state === "confirming" && (
          <button onClick={() => setState("open")} className="text-[11px] text-white/40 hover:text-white/70">
            cancel
          </button>
        )}
      </div>
      {error && <p className="mt-1 text-[10px] text-[#eb5757]">{error}</p>}
    </div>
  );
}

function summariseInput(input: Record<string, unknown>): string {
  return Object.entries(input)
    .map(([k, v]) => `${k}=${typeof v === "object" ? JSON.stringify(v) : String(v)}`)
    .join(", ")
    .slice(0, 80);
}

function truncate(text: string, max: number): string {
  return text.length <= max ? text : `${text.slice(0, max - 1)}…`;
}
