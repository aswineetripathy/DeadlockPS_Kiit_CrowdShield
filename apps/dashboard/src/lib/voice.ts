/** Voice in and out, browser-native (PRD §8.1, task 6.5).
 *
 * `SpeechRecognition` for "what's happening at Gate 3 and what should I do?",
 * `speechSynthesis` for the reply. Zero infrastructure, zero cost, no audio
 * ever leaves the browser — which also means no consent question about
 * recording a control room.
 *
 * **Push-to-talk, never open-mic.** PRD §8.1 calls an always-on microphone in
 * a noisy control room "a usability trap", and it is worse than that: a room
 * where people are shouting about a crowd incident will transcribe the
 * shouting. Recognition starts on press and stops on release.
 *
 * Support is genuinely partial — `SpeechRecognition` is a Chrome/Edge/Safari
 * feature and Firefox does not implement it. `voiceSupport()` reports each
 * direction separately so the UI can offer speech output on a browser that
 * cannot listen, rather than hiding both.
 */

type SpeechRecognitionLike = {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  start(): void;
  stop(): void;
  abort(): void;
  onresult: ((event: { results: ArrayLike<ArrayLike<{ transcript: string }>> }) => void) | null;
  onerror: ((event: { error: string }) => void) | null;
  onend: (() => void) | null;
};

type RecognitionCtor = new () => SpeechRecognitionLike;

function recognitionCtor(): RecognitionCtor | null {
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function voiceSupport(): { listen: boolean; speak: boolean } {
  return {
    listen: typeof window !== "undefined" && recognitionCtor() !== null,
    speak: typeof window !== "undefined" && "speechSynthesis" in window,
  };
}

export interface Listener {
  stop: () => void;
}

/** Start listening. Returns a handle whose `stop()` ends the turn — the
 * caller holds it for as long as the button is held down. */
export function listen(handlers: {
  onPartial?: (text: string) => void;
  onFinal: (text: string) => void;
  onError?: (message: string) => void;
  lang?: string;
}): Listener | null {
  const Ctor = recognitionCtor();
  if (!Ctor) return null;

  const recognition = new Ctor();
  recognition.lang = handlers.lang ?? "en-IN";
  recognition.continuous = false;
  recognition.interimResults = true;
  let latest = "";

  recognition.onresult = (event) => {
    let text = "";
    for (let i = 0; i < event.results.length; i++) text += event.results[i][0].transcript;
    latest = text.trim();
    handlers.onPartial?.(latest);
  };
  recognition.onerror = (event) => {
    // "no-speech" and "aborted" are what a released button sounds like, not
    // failures worth putting on a control-room screen.
    if (event.error !== "no-speech" && event.error !== "aborted") {
      handlers.onError?.(event.error);
    }
  };
  recognition.onend = () => {
    if (latest) handlers.onFinal(latest);
  };

  try {
    recognition.start();
  } catch (e) {
    handlers.onError?.(String(e));
    return null;
  }
  return { stop: () => recognition.stop() };
}

/** Read a reply aloud. Chunked by sentence so `cancel()` interrupts promptly:
 * a single utterance of a long answer cannot be stopped part-way in most
 * implementations, and an operator who has moved on should not have to listen
 * to the rest of it. */
export function speak(text: string, lang = "en-IN"): void {
  if (!voiceSupport().speak) return;
  const clean = text.replace(/[*_`#]/g, "").trim();
  if (!clean) return;
  window.speechSynthesis.cancel();
  for (const sentence of clean.split(/(?<=[.!?])\s+/)) {
    if (!sentence) continue;
    const utterance = new SpeechSynthesisUtterance(sentence);
    utterance.lang = lang;
    utterance.rate = 1.05;
    window.speechSynthesis.speak(utterance);
  }
}

export function stopSpeaking(): void {
  if (voiceSupport().speak) window.speechSynthesis.cancel();
}
