/** ECHO's "Ce funcționează" data (BE-14): median views and shares per type of edit, and the headline built from it. */
import { getJson } from './api';
import type { FestivalId } from './data';

export type InsightsSource = 'real' | 'simulated';
export type InsightsMetric = 'views' | 'shares';

export interface InsightsGroup { value: string; label: string; n: number; median_views: number; median_shares: number; vs_overall: number | null; low_sample: boolean }
export interface InsightsDimension { key: string; label: string; groups: InsightsGroup[] }
export interface InsightsHeadline { dimension: string; value: string; vs_overall: number }
export interface EditInsights {
  source: InsightsSource;
  simulated: boolean;
  festival: FestivalId | null;
  n_clips: number;
  min_n: number;
  dimensions: InsightsDimension[];
  headline: InsightsHeadline | null;
}

export function fetchEditInsights(source: InsightsSource, festival: FestivalId | null): Promise<EditInsights> {
  const query = new URLSearchParams({ source });
  if (festival) query.set('festival', festival);
  return getJson<EditInsights>(`/api/staff/insights/edits?${query}`);
}

export const medianOf = (group: InsightsGroup, metric: InsightsMetric) => (metric === 'views' ? group.median_views : group.median_shares);

export const formatRatio = (ratio: number) => ratio.toFixed(1).replace(/\.0$/, '').replace('.', ',');

/** "1,3×", or "—" when the server could not compare (the median of all clips is 0 views). */
export const ratioText = (ratio: number | null) => (ratio === null ? '—' : `${formatRatio(ratio)}×`);

const SUBJECT: Record<string, (label: string) => string> = {
  hook_type: (label) => `Clipurile care încep cu ${label}`,
  duration_bucket: (label) => `Clipurile care durează ${label}`,
  cut_len_bucket: (label) => `Clipurile în care un cadru durează în medie ${label}`,
  official_bucket: (label) => `Clipurile cu ${label} imagini oficiale`,
  slow_motion: (label) => `Clipurile ${label}`,
};

export const NO_HEADLINE = 'Încă nu iese în evidență niciun tip de montaj.';

export function headlineText(insights: EditInsights): string {
  const { headline } = insights;
  if (!headline || headline.vs_overall <= 1) return NO_HEADLINE;
  const dimension = insights.dimensions.find((d) => d.key === headline.dimension);
  const group = dimension?.groups.find((g) => g.value === headline.value);
  if (!dimension || !group) return NO_HEADLINE;
  const subject = SUBJECT[dimension.key]?.(group.label) ?? `Clipurile cu „${group.label}” (${dimension.label.toLowerCase()})`;
  return `${subject} au de ${formatRatio(headline.vs_overall)} ori mai multe vizualizări.`;
}

/** "Cu GLOW vs fără GLOW" (BE-16, US-13): the fans' TikToks made with GLOW against those posted without it. */
export interface OriginGroup { origin: 'glow' | 'external'; n: number; median_views: number | null; median_shares: number | null; low_sample: boolean }
export interface OriginInsights { source: InsightsSource; simulated: boolean; festival: FestivalId | null; min_n: number; groups: OriginGroup[]; vs_external: number | null }

export function fetchOriginInsights(source: InsightsSource, festival: FestivalId | null): Promise<OriginInsights> {
  const query = new URLSearchParams({ source });
  if (festival) query.set('festival', festival);
  return getJson<OriginInsights>(`/api/staff/insights/origin?${query}`);
}

export const ORIGIN_LABEL: Record<OriginGroup['origin'], string> = { glow: 'Cu GLOW', external: 'Fără GLOW' };

/** The comparison's sentence: how many times more views, either way, or why there is no comparison yet. */
export function originText(insights: OriginInsights): string {
  const ratio = insights.vs_external;
  if (ratio === null) return `Încă nu se poate compara: e nevoie de cel puțin ${insights.min_n} postări în fiecare grup.`;
  if (ratio >= 1) return `Postările făcute cu GLOW au de ${formatRatio(ratio)} ori mai multe vizualizări decât cele fără GLOW.`;
  return `Postările fără GLOW au de ${formatRatio(1 / ratio)} ori mai multe vizualizări decât cele făcute cu GLOW.`;
}
