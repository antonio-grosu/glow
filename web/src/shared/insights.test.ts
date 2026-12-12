import { describe, expect, it } from 'vitest';
import { formatRatio, headlineText, NO_HEADLINE, ratioText, type EditInsights, type InsightsHeadline } from './insights';

const group = (value: string, label: string) => ({ value, label, n: 40, median_views: 1000, median_shares: 10, vs_overall: 1, low_sample: false });

const insights = (headline: InsightsHeadline | null): EditInsights => ({
  source: 'simulated',
  simulated: true,
  festival: null,
  n_clips: 600,
  min_n: 5,
  dimensions: [
    { key: 'hook_type', label: 'Deschiderea', groups: [group('scream_drop', 'țipătul de la drop')] },
    { key: 'duration_bucket', label: 'Lungimea clipului', groups: [group('≤15 s', 'până la 15 s')] },
    { key: 'cut_len_bucket', label: 'Lungimea medie a cadrului', groups: [group('1–2 s', '1–2 s')] },
    { key: 'official_bucket', label: 'Imagini oficiale', groups: [group('1–20%', '1–20%')] },
    { key: 'slow_motion', label: 'Slow motion', groups: [group('true', 'cu slow motion')] },
    { key: 'caption_template', label: 'Textul de pe ecran', groups: [group('pov_drop', 'POV la drop')] },
  ],
  headline,
});

describe('headlineText', () => {
  it.each([
    ['hook_type', 'scream_drop', 'Clipurile care încep cu țipătul de la drop au de 1,4 ori mai multe vizualizări.'],
    ['duration_bucket', '≤15 s', 'Clipurile care durează până la 15 s au de 1,4 ori mai multe vizualizări.'],
    ['cut_len_bucket', '1–2 s', 'Clipurile în care un cadru durează în medie 1–2 s au de 1,4 ori mai multe vizualizări.'],
    ['official_bucket', '1–20%', 'Clipurile cu 1–20% imagini oficiale au de 1,4 ori mai multe vizualizări.'],
    ['slow_motion', 'true', 'Clipurile cu slow motion au de 1,4 ori mai multe vizualizări.'],
    ['caption_template', 'pov_drop', 'Clipurile cu „POV la drop” (textul de pe ecran) au de 1,4 ori mai multe vizualizări.'],
  ])('builds the sentence for %s', (dimension, value, sentence) => {
    expect(headlineText(insights({ dimension, value, vs_overall: 1.42 }))).toBe(sentence);
  });

  it('says nothing stands out without a headline', () => {
    expect(headlineText(insights(null))).toBe(NO_HEADLINE);
  });

  it('says nothing stands out when the best group is not above the median of all clips', () => {
    expect(headlineText(insights({ dimension: 'hook_type', value: 'scream_drop', vs_overall: 1 }))).toBe(NO_HEADLINE);
  });

  it('says nothing stands out when the headline names a group the data does not have', () => {
    expect(headlineText(insights({ dimension: 'hook_type', value: 'cheering', vs_overall: 1.3 }))).toBe(NO_HEADLINE);
  });
});

describe('formatRatio', () => {
  it.each([[1.42, '1,4'], [2, '2'], [1.96, '2'], [0.84, '0,8'], [12.25, '12,3']])('%s → %s', (ratio, text) => {
    expect(formatRatio(ratio)).toBe(text);
  });
});

describe('ratioText', () => {
  it('shows the ratio, or a dash when the server sends null (all clips at 0 views)', () => {
    expect(ratioText(1.33)).toBe('1,3×');
    expect(ratioText(null)).toBe('—');
  });
});
