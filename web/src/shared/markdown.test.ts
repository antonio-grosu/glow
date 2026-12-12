import { describe, expect, it } from 'vitest';
import { parseInline, parseMarkdown } from './markdown';

const plain = (text: string) => ({ text, bold: false });
const bold = (text: string) => ({ text, bold: true });

describe('parseInline', () => {
  it('finds bold pieces', () => expect(parseInline('a **b** c **d**')).toEqual([plain('a '), bold('b'), plain(' c '), bold('d')]));
  it('keeps an unclosed or empty ** as written', () => {
    expect(parseInline('5 ** 2')).toEqual([plain('5 ** 2')]);
    expect(parseInline('**neînchis')).toEqual([plain('**neînchis')]);
  });
  it('keeps HTML as text', () => expect(parseInline('<b>x</b>')).toEqual([plain('<b>x</b>')]));
});

describe('parseMarkdown', () => {
  it('reads headings, paragraphs, lists and quotes', () => {
    const text = [
      '> **CIORNĂ:** nu e textul final.',
      '> A doua linie.',
      '',
      'Primul paragraf',
      'continuă aici.',
      '## Titlu ##',
      '- unu',
      '  continuare',
      '* doi',
      '',
      '1. primul',
      '2) al doilea',
    ].join('\n');
    expect(parseMarkdown(text)).toEqual([
      { kind: 'quote', blocks: [{ kind: 'paragraph', inlines: [bold('CIORNĂ:'), plain(' nu e textul final. A doua linie.')] }] },
      { kind: 'paragraph', inlines: [plain('Primul paragraf continuă aici.')] },
      { kind: 'heading', level: 2, inlines: [plain('Titlu')] },
      { kind: 'list', ordered: false, items: [[plain('unu continuare')], [plain('doi')]] },
      { kind: 'list', ordered: true, items: [[plain('primul')], [plain('al doilea')]] },
    ]);
  });

  it('does not take #hashtags for headings, and reads Windows line ends', () => {
    expect(parseMarkdown('#BeachPlease\r\n\r\n# Sus')).toEqual([
      { kind: 'paragraph', inlines: [plain('#BeachPlease')] },
      { kind: 'heading', level: 1, inlines: [plain('Sus')] },
    ]);
  });

  it('reads nothing from an empty text', () => expect(parseMarkdown(' \n\n')).toEqual([]));
});
