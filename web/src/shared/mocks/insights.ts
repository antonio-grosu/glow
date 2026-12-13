/**
 * GET /api/staff/insights/edits from the BE-14 contract. "simulated" is an invented dataset of 600 clips (one slow-motion
 * group is deliberately below min_n); a festival keeps a fixed share of it. "real" has no linked posts yet.
 */
import { FESTIVALS, type FestivalId } from '../data';
import type { MockRoute } from '.';

const MIN_N = 5;
const ALL_CLIPS = { median_views: 31200, median_shares: 410 };

type GroupRow = [value: string, label: string, n: number, medianViews: number, medianShares: number];
const DIMENSIONS: { key: string; label: string; groups: GroupRow[] }[] = [
  { key: 'hook_type', label: 'Deschiderea', groups: [
    ['scream_drop', 'țipătul de la drop', 143, 44300, 590],
    ['scream', 'un țipăt', 118, 36100, 470],
    ['singing_chorus', 'refrenul cântat', 131, 33800, 455],
    ['singing', 'cântatul fanului', 92, 27400, 360],
    ['cheering', 'uralele', 81, 24100, 300],
    ['none', 'niciun moment puternic', 35, 15200, 190],
  ] },
  { key: 'duration_bucket', label: 'Lungimea clipului', groups: [
    ['≤15 s', 'până la 15 s', 188, 35600, 450],
    ['15–30 s', '15–30 s', 247, 33900, 440],
    ['30–60 s', '30–60 s', 129, 24800, 330],
    ['> 60 s', 'peste 60 s', 36, 14100, 170],
  ] },
  { key: 'cut_len_bucket', label: 'Lungimea medie a cadrului', groups: [
    ['< 1 s', 'sub 1 s', 61, 22500, 280],
    ['1–2 s', '1–2 s', 254, 37900, 505],
    ['2–4 s', '2–4 s', 221, 29600, 390],
    ['> 4 s', 'peste 4 s', 64, 18800, 230],
  ] },
  { key: 'official_bucket', label: 'Imagini oficiale', groups: [
    ['0%', '0%', 142, 26300, 350],
    ['1–20%', '1–20%', 301, 34800, 460],
    ['21–40%', '21–40%', 157, 30100, 400],
  ] },
  { key: 'slow_motion', label: 'Slow motion', groups: [
    ['true', 'cu slow motion', 4, 51000, 700],
    ['false', 'fără slow motion', 596, 31100, 405],
  ] },
];

export const FESTIVAL_SHARE: Record<FestivalId, number> = {
  beachplease: 0.45, galaxia: 0.12, nebulax: 0.1, rockdays: 0.08, stardust: 0.08, zilelemarii: 0.07, retrograde: 0.06, kpopdays: 0.04,
};

export const isFestival = (id: string | null): id is FestivalId => FESTIVALS.some((f) => f.id === id);

function simulated(festival: FestivalId | null) {
  const share = festival ? FESTIVAL_SHARE[festival] : 1;
  const dimensions = DIMENSIONS.map(({ key, label, groups }) => ({
    key,
    label,
    groups: groups
      .map(([value, groupLabel, n, medianViews, medianShares]) => ({ value, label: groupLabel, n: Math.round(n * share), median_views: medianViews, median_shares: medianShares }))
      .filter((g) => g.n > 0)
      .map((g) => ({ ...g, vs_overall: Math.round((g.median_views / ALL_CLIPS.median_views) * 100) / 100, low_sample: g.n < MIN_N })),
  }));
  const candidates = dimensions.flatMap((d) => d.groups.filter((g) => !g.low_sample).map((g) => ({ dimension: d.key, value: g.value, vs_overall: g.vs_overall })));
  const headline = candidates.reduce<(typeof candidates)[number] | null>((best, c) => (!best || c.vs_overall > best.vs_overall ? c : best), null);
  const nClips = dimensions[0].groups.reduce((sum, g) => sum + g.n, 0);
  return { source: 'simulated', simulated: true, festival, n_clips: nClips, min_n: MIN_N, overall: ALL_CLIPS, dimensions, headline };
}

const realWithoutPosts = (festival: FestivalId | null) => ({ source: 'real', simulated: false, festival, n_clips: 0, min_n: MIN_N, overall: null, dimensions: [], headline: null });

export const insightsMocks: MockRoute[] = [
  {
    method: 'GET',
    path: '/api/staff/insights/edits',
    answer: ({ query }) => {
      const asked = query.get('festival');
      const festival = isFestival(asked) ? asked : null;
      return { body: query.get('source') === 'real' ? realWithoutPosts(festival) : simulated(festival) };
    },
  },
];
