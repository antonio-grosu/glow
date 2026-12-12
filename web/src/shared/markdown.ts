/**
 * A tiny Markdown reader for the terms' text (BE-20 `text_md`): headings, paragraphs, lists, quotes and **bold**. It
 * returns plain text pieces, never HTML: React draws them as text, so `<script>` in the text stays visible characters.
 * Anything else (links, italics, tables) is shown as written.
 */
export interface Inline { text: string; bold: boolean }
export type Block =
  | { kind: 'heading'; level: number; inlines: Inline[] }
  | { kind: 'paragraph'; inlines: Inline[] }
  | { kind: 'list'; ordered: boolean; items: Inline[][] }
  | { kind: 'quote'; blocks: Block[] };

const HEADING = /^(#{1,6})\s+(.*?)(?:\s+#+)?\s*$/;   // "## Titlu ##" -> Titlu; "## Limbajul C#" keeps its #
const BULLET = /^\s*[-*+]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const QUOTE = /^\s*>\s?(.*)$/;

const isSpace = (char: string | undefined) => char === undefined || /\s/.test(char);

/**
 * "a **b** c" -> [a ][b, bold][ c]. A ** opens bold before a non-space and closes after one; an unclosed ** stays
 * as written. One pass over the text: when an opening ** finds no closing one, no later ** can, so the rest is text.
 */
export function parseInline(text: string): Inline[] {
  const pieces: Inline[] = [];
  let done = 0;
  let open = text.indexOf('**');
  while (open >= 0) {
    if (isSpace(text[open + 2])) { open = text.indexOf('**', open + 1); continue; }
    let close = text.indexOf('**', open + 3);
    while (close >= 0 && isSpace(text[close - 1])) close = text.indexOf('**', close + 1);
    if (close < 0) break;
    if (open > done) pieces.push({ text: text.slice(done, open), bold: false });
    pieces.push({ text: text.slice(open + 2, close), bold: true });
    done = close + 2;
    open = text.indexOf('**', done);
  }
  if (done < text.length) pieces.push({ text: text.slice(done), bold: false });
  return pieces;
}

export function parseMarkdown(markdown: string): Block[] {
  const lines = markdown.replace(/\r\n?/g, '\n').split('\n');
  const blocks: Block[] = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const heading = HEADING.exec(line);
    if (heading) {
      blocks.push({ kind: 'heading', level: heading[1].length, inlines: parseInline(heading[2]) });
      i++;
    } else if (QUOTE.test(line)) {
      const quoted: string[] = [];
      for (; i < lines.length && QUOTE.test(lines[i]); i++) quoted.push(QUOTE.exec(lines[i])![1]);
      blocks.push({ kind: 'quote', blocks: parseMarkdown(quoted.join('\n')) });
    } else if (BULLET.test(line) || NUMBERED.test(line)) {
      const ordered = !BULLET.test(line);
      const marker = ordered ? NUMBERED : BULLET;
      const items: string[] = [];
      for (; i < lines.length && lines[i].trim(); i++) {
        const item = marker.exec(lines[i]);
        if (item) items.push(item[1]);
        else if (items.length && /^\s/.test(lines[i])) items[items.length - 1] += ` ${lines[i].trim()}`;
        else break;
      }
      blocks.push({ kind: 'list', ordered, items: items.map(parseInline) });
    } else {
      const paragraph: string[] = [];
      for (; i < lines.length && lines[i].trim() && !HEADING.test(lines[i]) && !QUOTE.test(lines[i]) && !BULLET.test(lines[i]) && !NUMBERED.test(lines[i]); i++) paragraph.push(lines[i].trim());
      blocks.push({ kind: 'paragraph', inlines: parseInline(paragraph.join(' ')) });
    }
  }
  return blocks;
}
