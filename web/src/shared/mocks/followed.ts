/**
 * BE-16 before it exists: TikToks followed without GLOW (kept in memory until the page reloads), their stats, and the
 * staff comparison. The same link checks as the clip posts (posts.tiktokLinkIn); a video id ending in 404 is private
 * or deleted (422), one ending in 504 times out. One external post is seeded. The comparison is simulated data.
 */
import { FESTIVALS } from '../data';
import type { FollowedPost } from '../followed';
import type { OriginInsights } from '../insights';
import { tiktokLinkIn, type Post } from '../posts';
import { notFound, refresh, snapshot, stats } from './stats';
import type { MockAnswer, MockRoute } from '.';

const LIMIT = 50;
const error = (status: number, code: string, detail: string): MockAnswer => ({ status, body: { detail, code } });

function post(videoId: string, user: string, festival: Post['festival'], linkedAt: string): Post {
  return {
    id: `x_${videoId.slice(-6)}`, clip_id: null, origin: 'external', festival, platform: 'tiktok', url: `https://www.tiktok.com/@${user}/video/${videoId}`,
    video_id: videoId, author_name: user, title: 'Seara la Beach, Please! fără GLOW', thumbnail_url: `https://p16-sign.tiktokcdn.com/mock/${videoId}.jpeg`,
    verified: false, demo_verified: false, checked: true, status: 'active', linked_at: linkedAt,
  };
}

const followed: Post[] = [post('7300000000000000123', 'andra.cst', 'beachplease', '2026-07-10T22:30:00Z')];
const withNumbers = (p: Post): FollowedPost => ({ ...p, latest: snapshot(p, Date.now()), source: 'simulated' });

function follow(body: unknown): MockAnswer {
  const { url, festival } = (body ?? {}) as { url?: string; festival?: string };
  const found = tiktokLinkIn(String(url ?? ''));
  if (!found) return error(400, 'not_a_tiktok_video', 'this is not a link to a TikTok video');
  if (!FESTIVALS.some((f) => f.id === festival)) return error(400, 'unknown_festival', 'unknown festival');
  const match = /\/@([A-Za-z0-9._]+)\/video\/([0-9]+)/.exec(found);
  const [user, videoId] = match ? [match[1], match[2]] : ['andra.cst', '7300000000000000999'];
  if (videoId.endsWith('404')) return error(422, 'tiktok_video_unavailable', 'TikTok does not show this video: is it public?');
  if (videoId.endsWith('504')) return error(504, 'tiktok_unreachable', 'TikTok did not answer, try again');
  if (followed.some((p) => p.video_id === videoId)) return error(409, 'already_tracked', 'this video is already followed');
  if (followed.length >= LIMIT) return error(409, 'external_post_limit', `you can follow at most ${LIMIT} posts made without GLOW`);
  const added = post(videoId, user, festival as Post['festival'], new Date().toISOString());
  followed.unshift(added);
  return { status: 201, body: added };
}

function page(query: URLSearchParams): MockAnswer {
  const limit = Number(query.get('limit') ?? 20);
  const before = query.get('before');
  const start = before ? followed.findIndex((p) => p.id === before) + 1 : 0;
  const shown = followed.slice(start, start + limit).map(withNumbers);
  return { body: { posts: shown, next: start + limit < followed.length ? shown[shown.length - 1].id : null } };
}

const ORIGIN: OriginInsights = {
  source: 'simulated', simulated: true, festival: null, min_n: 5, vs_external: 1.79,
  groups: [{ origin: 'glow', n: 42, median_views: 31200, median_shares: 410, low_sample: false }, { origin: 'external', n: 18, median_views: 17400, median_shares: 190, low_sample: false }],
};
const EMPTY_REAL: OriginInsights = {
  source: 'real', simulated: false, festival: null, min_n: 5, vs_external: null,
  groups: [{ origin: 'glow', n: 0, median_views: null, median_shares: null, low_sample: true }, { origin: 'external', n: 0, median_views: null, median_shares: null, low_sample: true }],
};

const findFollowed = (id: string) => followed.find((p) => p.id === id);

export const followedMocks: MockRoute[] = [
  { method: 'GET', path: '/api/posts', answer: ({ query }) => (query.get('origin') === 'external' ? page(query) : null) },
  { method: 'POST', path: '/api/posts', answer: ({ body }) => follow(body) },
  { method: 'DELETE', path: '/api/posts/:id', answer: ({ params }) => {
    const index = followed.findIndex((p) => p.id === params.id);
    if (index < 0) return notFound;
    followed.splice(index, 1);
    return { status: 204 };
  } },
  { method: 'GET', path: '/api/posts/:id/stats', answer: ({ params }) => { const found = findFollowed(params.id); return found ? { body: stats(found) } : notFound; } },
  { method: 'POST', path: '/api/posts/:id/refresh', answer: ({ params }) => { const found = findFollowed(params.id); return found ? refresh(found) : notFound; } },
  { method: 'GET', path: '/api/staff/insights/origin', answer: ({ query }) => ({ body: { ...(query.get('source') === 'real' ? EMPTY_REAL : ORIGIN), festival: query.get('festival') } }) },
];
