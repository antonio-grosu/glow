import { describe, expect, it } from 'vitest';
import { asFollowed, withFollowedPage, type FollowedPost } from './followed';
import type { Post } from './posts';

const post = (id: string): Post => ({
  id, clip_id: null, origin: 'external', festival: 'beachplease', platform: 'tiktok', url: `https://www.tiktok.com/@ana/video/${id}`, video_id: id,
  author_name: 'ana', title: null, thumbnail_url: null, verified: false, demo_verified: false, checked: true, status: 'active', linked_at: '2026-07-10T22:30:00Z',
});

describe('asFollowed', () => {
  it('starts a just-followed post with no numbers', () => {
    expect(asFollowed(post('1'))).toMatchObject({ id: '1', latest: null, source: null });
  });
});

describe('withFollowedPage', () => {
  it('adds the next page after the posts shown, without showing a post twice', () => {
    const shown: FollowedPost[] = [asFollowed(post('3')), asFollowed(post('2'))];
    expect(withFollowedPage(shown, [asFollowed(post('2')), asFollowed(post('1'))]).map((p) => p.id)).toEqual(['3', '2', '1']);
  });
});
