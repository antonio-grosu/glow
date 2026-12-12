/**
 * BE-07 before it exists: stats of the mock posts and the fan's totals. Numbers grow with the time since the post was
 * linked, seeded by its video id, and are "simulated" unless the video id ends in 777 ("tiktok"). A video id ending
 * in 500 has a provider error; one ending in 410 is deleted on TikTok after its first stats. "Reîmprospătează" works
 * once a minute per post, as on the server.
 */
import type { Post } from '../posts';
import type { PostStats, Snapshot, StatsSource } from '../stats';
import { mockClips } from './clips';
import { mockTikTok } from './tiktok';
import type { MockAnswer, MockRoute } from '.';

const STEP_MS = 15 * 60_000;
const POINTS = 12;
const REFRESH_EVERY_MS = 60_000;
const refreshedAt = new Map<string, number>();

const findPost = (clipId: string, postId: string): Post | undefined => mockClips.find((c) => c.id === clipId)?.posts.find((p) => p.id === postId);
const sourceOf = (post: Post): StatsSource => (post.video_id.endsWith('777') ? 'tiktok' : 'simulated');

export function snapshot(post: Post, at: number): Snapshot {
  const seed = Number(post.video_id.slice(-3)) || 1;
  const views = Math.round(1200 + seed * 7 + ((at - Date.parse(post.linked_at)) / STEP_MS + POINTS) ** 1.6 * 90);
  return { fetched_at: new Date(at).toISOString(), views, likes: Math.round(views * 0.11), comments: Math.round(views * 0.006), shares: Math.round(views * 0.03), source: sourceOf(post) };
}

export function stats(post: Post): PostStats {
  const now = Date.now();
  const history = Array.from({ length: POINTS }, (_, i) => snapshot(post, now - (POINTS - 1 - i) * STEP_MS));
  const body: PostStats = {
    source: sourceOf(post), latest: history[history.length - 1], history,
    last_error: post.video_id.endsWith('500') ? 'TikTok did not answer' : null,
    next_refresh_at: post.status === 'gone' ? null : new Date(now + STEP_MS).toISOString(),
    demo_tiktok: mockTikTok().connected,
  };
  if (post.video_id.endsWith('410')) post.status = 'gone';
  return body;
}

export const notFound: MockAnswer = { status: 404, body: { detail: 'no such post', code: 'not_found' } };

export function refresh(post: Post): MockAnswer {
  const wait = REFRESH_EVERY_MS - (Date.now() - (refreshedAt.get(post.id) ?? 0));
  if (wait > 0) {
    const retryAfterS = Math.ceil(wait / 1000);
    return { status: 429, body: { detail: `refresh again in ${retryAfterS} s`, code: 'refresh_too_soon', retry_after_s: retryAfterS } };
  }
  refreshedAt.set(post.id, Date.now());
  return { body: stats(post) };
}

function totals(): MockAnswer {
  const posts = mockClips.flatMap((c) => c.posts);
  const latest = posts.map((p) => snapshot(p, Date.now()));
  const sum = (key: 'views' | 'likes' | 'comments' | 'shares') => latest.reduce((s, x) => s + x[key], 0);
  return { body: { posts: posts.length, views: sum('views'), likes: sum('likes'), comments: sum('comments'), shares: sum('shares'), simulated: latest.some((x) => x.source === 'simulated') } };
}

export const statsMocks: MockRoute[] = [
  { method: 'GET', path: '/api/clips/:id/posts/:postId/stats', answer: ({ params }) => { const post = findPost(params.id, params.postId); return post ? { body: stats(post) } : notFound; } },
  { method: 'POST', path: '/api/clips/:id/posts/:postId/refresh', answer: ({ params }) => { const post = findPost(params.id, params.postId); return post ? refresh(post) : notFound; } },
  { method: 'GET', path: '/api/me/stats', answer: totals },
];
