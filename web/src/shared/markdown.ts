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

const HEADING = /^(#{1,6})\s+(.*?)\s*#*\s*$/;
const BULLET = /^\s*[-*+]\s+(.*)$/;
const NUMBERED = /^\s*\d+[.)]\s+(.*)$/;
const QUOTE = /^\s*>\s?(.*)$/;

/** "a **b** c" -> [a ][b, bold][ c]. An unclosed ** stays as written. */
export function parseInline(text: string): Inline[] {
  const parts = text.split(/\*\*(?=\S)(.+?)(?<=\S)\*\*/);
  return parts.map((part, i) => ({ text: part, bold: i % 2 === 1 })).filter((piece) => piece.text);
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
