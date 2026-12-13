/**
 * TikToks the fan posted without GLOW and follows anyway (BE-16, US-13): for analysis only. They never count for
 * perks and are never compared for the fan; staff see the aggregate "Cu GLOW vs fără GLOW" (insights.ts).
 */
import { apiFetch, getJson } from './api';
import type { FestivalId } from './data';
import type { Post } from './posts';
import type { Snapshot, StatsSource } from './stats';

export const MAX_FOLLOWED = 50;
export const PAGE_SIZE = 20;

export interface FollowedPost extends Post { latest: Snapshot | null; source: StatsSource | null }
export interface FollowedPage { posts: FollowedPost[]; next: string | null }

export function fetchFollowed(before: string | null = null): Promise<FollowedPage> {
  const query = new URLSearchParams({ origin: 'external', limit: String(PAGE_SIZE) });
  if (before) query.set('before', before);
  return getJson<FollowedPage>(`/api/posts?${query}`);
}

export async function followTikTok(text: string, festival: FestivalId): Promise<Post> {
  const response = await apiFetch('/api/posts', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ url: text, festival }) });
  return response.json();
}

export async function unfollow(postId: string): Promise<void> {
  await apiFetch(`/api/posts/${encodeURIComponent(postId)}`, { method: 'DELETE' });
}

/** A followed post just added: it has no numbers until its first snapshot. */
export const asFollowed = (post: Post): FollowedPost => ({ ...post, latest: null, source: null });

/** The newest first, without a post shown twice when pages overlap. */
export function withFollowedPage(shown: FollowedPost[], page: FollowedPost[]): FollowedPost[] {
  const known = new Set(shown.map((p) => p.id));
  return [...shown, ...page.filter((p) => !known.has(p.id))];
}
