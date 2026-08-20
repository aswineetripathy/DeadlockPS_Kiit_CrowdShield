/** Server-Sent Events over a `fetch` POST.
 *
 * `EventSource` is GET-only, and the copilot turn carries a message body and
 * a conversation history — so the stream is read off `fetch`'s
 * `ReadableStream` and framed here. The format is the same one the server
 * writes (`event:` and `data:` lines, blank line between frames); this parser
 * exists because the browser's own only comes attached to the wrong verb. */
export interface SSEFrame {
  event: string;
  data: string;
}

export async function* readSSE(response: Response, signal?: AbortSignal): AsyncGenerator<SSEFrame> {
  if (!response.body) throw new Error("no response body to stream");
  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  try {
    while (!signal?.aborted) {
      const { done, value } = await reader.read();
      if (done) break;
      buffer += decoder.decode(value, { stream: true });

      let split: number;
      // A frame ends at a blank line. Anything after the last one is a
      // partial frame and stays in the buffer until the next chunk.
      while ((split = buffer.indexOf("\n\n")) >= 0) {
        const frame = buffer.slice(0, split);
        buffer = buffer.slice(split + 2);
        let event = "message";
        let data = "";
        for (const line of frame.split("\n")) {
          if (line.startsWith("event: ")) event = line.slice(7).trim();
          else if (line.startsWith("data: ")) data += line.slice(6);
        }
        if (data) yield { event, data };
      }
    }
  } finally {
    await reader.cancel().catch(() => {});
  }
}
