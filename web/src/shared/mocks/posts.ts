/**
 * BE-06 before its endpoints exist: link a TikTok post to a mock clip, unlink it. The pasted text is checked like the
 * server does (posts.tiktokLinkIn). To see every error: a video id ending in 404 is private or deleted (422), one
 * ending in 504 times out (504), and a video already linked to another clip is 409 already_linked. Short links
 * resolve to a made-up video. TikTok's oEmbed gives no author or title any more (BE-06, 17:17 decision): mocked
 * posts have them, as a checked page would.
 */
import { tiktokLinkIn, type Post } from '../posts';
import { findMockClip, mockClips } from './clips';
import { mockTikTok } from './tiktok';
import type { MockAnswer, MockRoute } from '.';

const error = (status: number, code: string, detail: string): MockAnswer => ({ status, body: { detail, code } });

function videoOf(link: string): { user: string; id: string } {
  const video = /\/@([A-Za-z0-9._]+)\/video\/([0-9]+)/.exec(link);
  return video ? { user: video[1], id: video[2] } : { user: 'andra.cst', id: '7312345678901234567' };
}

function link(clipId: string, body: unknown): MockAnswer {
  const clip = findMockClip(clipId);
  if (!clip) return error(404, 'not_found', `no clip '${clipId}'`);
  const found = tiktokLinkIn(String((body as { url?: unknown } | null)?.url ?? ''));
  if (!found) return error(400, 'not_a_tiktok_video', 'this is not a link to a TikTok video');
  if (clip.status !== 'finished') return error(409, 'clip_not_finished', 'the clip is not finished yet');
  const { user, id } = videoOf(found);
  if (id.endsWith('404')) return error(422, 'tiktok_video_unavailable', 'TikTok does not show this video: is it public?');
  if (id.endsWith('504')) return error(504, 'tiktok_unreachable', 'TikTok did not answer, try again');
  if (clip.posts.length || mockClips.some((c) => c.posts.some((p) => p.video_id === id))) return error(409, 'already_linked', 'this TikTok video is already linked to a clip');
  const post: Post = {
    id: `p_${id.slice(-6)}`, clip_id: clip.id, origin: 'glow', festival: clip.festival as Post['festival'], platform: 'tiktok', url: `https://www.tiktok.com/@${user}/video/${id}`, video_id: id, author_name: user,
    title: 'POV: ai țipat când a venit drop-ul la Yeat #beachplease', thumbnail_url: `https://p16-sign.tiktokcdn.com/mock/${id}.jpeg`, verified: false, demo_verified: mockTikTok().connected, checked: true,
    status: 'active', linked_at: new Date().toISOString(),
  };
  clip.posts.push(post);
  return { status: 201, body: post };
}

function unlink(clipId: string, postId: string): MockAnswer {
  const clip = findMockClip(clipId);
  const index = clip?.posts.findIndex((p) => p.id === postId) ?? -1;
  if (!clip || index < 0) return error(404, 'not_found', `no post '${postId}'`);
  clip.posts.splice(index, 1);
  return { status: 204 };
}

export const postsMocks: MockRoute[] = [
  { method: 'POST', path: '/api/clips/:id/posts', answer: ({ params, body }) => link(params.id, body) },
  { method: 'DELETE', path: '/api/clips/:id/posts/:postId', answer: ({ params }) => unlink(params.id, params.postId) },
];
