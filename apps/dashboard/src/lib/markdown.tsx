import type { ReactNode } from "react";

/** A small Markdown renderer for the after-action report (PRD §8.4).
 *
 * Deliberately not a library. The report is model-generated text, so the one
 * thing that actually matters is that it can never become markup: this builds
 * React elements and never touches `dangerouslySetInnerHTML`, which makes
 * injection structurally impossible rather than a sanitiser's job. The subset
 * is what the report prompt asks for — headings, tables, lists, bold, code —
 * and anything outside it degrades to plain text, which is the correct
 * failure for a document nobody has proof-read.
 */
export function renderMarkdown(source: string): ReactNode[] {
  const lines = source.split("\n");
  const out: ReactNode[] = [];
  let paragraph: string[] = [];
  let list: string[] = [];
  let key = 0;

  const flushParagraph = () => {
    if (!paragraph.length) return;
    out.push(
      <p key={key++} className="mb-3 text-[13px] leading-relaxed text-white/75">
        {inline(paragraph.join(" "))}
      </p>,
    );
    paragraph = [];
  };
  const flushList = () => {
    if (!list.length) return;
    out.push(
      <ul key={key++} className="mb-3 flex list-disc flex-col gap-1 pl-5 text-[13px] leading-relaxed text-white/75">
        {list.map((item, i) => (
          <li key={i}>{inline(item)}</li>
        ))}
      </ul>,
    );
    list = [];
  };
  const flushAll = () => {
    flushParagraph();
    flushList();
  };

  for (let i = 0; i < lines.length; i++) {
    const line = lines[i];
    const heading = /^(#{1,6})\s+(.*)$/.exec(line);
    if (heading) {
      flushAll();
      const level = heading[1].length;
      const size = level <= 2 ? "text-base font-semibold" : "text-sm font-medium";
      out.push(
        <h3 key={key++} className={`mb-2 mt-5 ${size} text-white/90`}>
          {inline(heading[2])}
        </h3>,
      );
      continue;
    }

    // A table: a header row, a separator, then body rows.
    if (line.trim().startsWith("|") && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1] ?? "")) {
      flushAll();
      const header = cells(line);
      const body: string[][] = [];
      i += 2;
      while (i < lines.length && lines[i].trim().startsWith("|")) body.push(cells(lines[i++]));
      i--;
      out.push(
        <div key={key++} className="mb-4 overflow-x-auto">
          <table className="w-full border-collapse text-[12px]">
            <thead>
              <tr className="border-b border-white/15">
                {header.map((cell, c) => (
                  <th key={c} className="px-2 py-1.5 text-left font-medium text-white/50">
                    {inline(cell)}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {body.map((row, r) => (
                <tr key={r} className="border-b border-white/5">
                  {row.map((cell, c) => (
                    <td key={c} className="px-2 py-1.5 align-top text-white/80">
                      {inline(cell)}
                    </td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>,
      );
      continue;
    }

    const bullet = /^\s*[-*]\s+(.*)$/.exec(line);
    if (bullet) {
      flushParagraph();
      list.push(bullet[1]);
      continue;
    }
    const numbered = /^\s*\d+\.\s+(.*)$/.exec(line);
    if (numbered) {
      flushParagraph();
      list.push(numbered[1]);
      continue;
    }

    if (!line.trim()) {
      flushAll();
      continue;
    }
    flushList();
    paragraph.push(line.trim());
  }
  flushAll();
  return out;
}

function cells(row: string): string[] {
  return row.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
}

/** `**bold**` and `` `code` ``. Everything else is text, on purpose. */
function inline(text: string): ReactNode[] {
  const out: ReactNode[] = [];
  const pattern = /(\*\*[^*]+\*\*|`[^`]+`)/g;
  let last = 0;
  let match: RegExpExecArray | null;
  let key = 0;
  while ((match = pattern.exec(text)) !== null) {
    if (match.index > last) out.push(text.slice(last, match.index));
    const token = match[0];
    if (token.startsWith("**")) {
      out.push(
        <strong key={key++} className="font-semibold text-white/95">
          {token.slice(2, -2)}
        </strong>,
      );
    } else {
      out.push(
        <code key={key++} className="rounded bg-white/10 px-1 font-mono text-[11px] text-white/85">
          {token.slice(1, -1)}
        </code>,
      );
    }
    last = match.index + token.length;
  }
  if (last < text.length) out.push(text.slice(last));
  return out;
}
