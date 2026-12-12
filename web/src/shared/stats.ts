/**
 * The stats of a linked post (BE-07, US-05): views, likes, comments and shares over time, and the fan's totals.
 * Until TikTok is connected (US-06) the numbers come from a simulated provider, and every one of them says so.
 */
import { ApiError, apiFetch, getJson } from './api';

export type StatsSource = 'tiktok' | 'simulated';

export interface Snapshot { fetched_at: string; views: number; likes: number; comments: number; shares: number; source: StatsSource }

export interface PostStats {
  source: StatsSource | null;
  latest: Snapshot | null;
  history: Snapshot[];
  last_error: string | null;
  next_refresh_at: string | null;
  demo_tiktok: boolean;
}

export interface MyTotals { posts: number; views: number; likes: number; comments: number; shares: number; simulated: boolean }

export type Refreshed = { kind: 'stats'; stats: PostStats } | { kind: 'too_soon'; retryAfterS: number };

export const REFETCH_MS = 60_000;

/** A post of a GLOW clip lives under its clip; a TikTok made without GLOW (BE-16) has none. */
const postPath = (clipId: string | null, postId: string) => (clipId
  ? `/api/clips/${encodeURIComponent(clipId)}/posts/${encodeURIComponent(postId)}`
  : `/api/posts/${encodeURIComponent(postId)}`);

export const fetchPostStats = (clipId: string | null, postId: string) => getJson<PostStats>(`${postPath(clipId, postId)}/stats`);

/** "Reîmprospătează": the numbers fetched now, or how long to wait (at most once a minute per post). */
export async function refreshPostStats(clipId: string | null, postId: string): Promise<Refreshed> {
  try {
    return { kind: 'stats', stats: await (await apiFetch(`${postPath(clipId, postId)}/refresh`, { method: 'POST' })).json() };
  } catch (error) {
    if (error instanceof ApiError && error.code === 'refresh_too_soon' && typeof error.extra.retry_after_s === 'number') {
      return { kind: 'too_soon', retryAfterS: error.extra.retry_after_s };
    }
    throw error;
  }
}

export const fetchMyTotals = () => getJson<MyTotals>('/api/me/stats');

export const sourceLabel = (source: StatsSource) => (source === 'tiktok' ? 'TikTok' : 'simulat');

/** The panel's source: "TikTok · DEMO" while the fan has the demo connection (the numbers stay simulated and say so). */
export const panelSourceLabel = (stats: Pick<PostStats, 'source' | 'demo_tiktok'>) =>
  stats.demo_tiktok ? 'TikTok · DEMO' : stats.source && sourceLabel(stats.source);

/** "actualizat acum 3 min", in whole minutes, then hours, then days. */
export function updatedAgo(fetchedAt: string, now: number = Date.now()): string {
  const minutes = Math.max(0, Math.floor((now - Date.parse(fetchedAt)) / 60_000));
  if (minutes < 1) return 'actualizat chiar acum';
  if (minutes < 60) return `actualizat acum ${minutes} min`;
  const hours = Math.floor(minutes / 60);
  if (hours < 24) return `actualizat acum ${hours} h`;
  return `actualizat acum ${Math.floor(hours / 24)} ${Math.floor(hours / 24) === 1 ? 'zi' : 'zile'}`;
}

const TIME = new Intl.DateTimeFormat('ro-RO', { timeZone: 'Europe/Bucharest', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
export const shortTime = (iso: string) => TIME.format(new Date(iso));

/** An SVG path of the views over time, filling width × height; a single snapshot or flat views draw a level line. */
export function trendPath(history: Pick<Snapshot, 'views'>[], width: number, height: number): string | null {
  if (!history.length) return null;
  const views = history.map((s) => s.views);
  const low = Math.min(...views);
  const span = Math.max(...views) - low;
  const x = (i: number) => (history.length === 1 ? [0, width] : [(i / (history.length - 1)) * width]);
  const y = (v: number) => (span === 0 ? height / 2 : height - ((v - low) / span) * height);
  const points = views.flatMap((v, i) => x(i).map((px) => `${px.toFixed(1)},${y(v).toFixed(1)}`));
  return `M${points.join(' L')}`;
}
