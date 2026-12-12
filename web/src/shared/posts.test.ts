import { afterEach, describe, expect, it, vi } from 'vitest';
import { answerFromMocks } from './mocks';
import { clipsMocks } from './mocks/clips';
import { postsMocks } from './mocks/posts';
import { linkPost, tiktokLinkIn, unlinkPost } from './posts';

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const VIDEO = 'https://www.tiktok.com/@andra.cst/video/7312345678901234567';

describe('the TikTok link in a pasted text', () => {
  it.each([
    ['a full video link', VIDEO, VIDEO],
    ['with tracking and a slash', `${VIDEO}/?is_from_webapp=1&sender_device=pc`, `${VIDEO}/?is_from_webapp=1&sender_device=pc`],
    ['m. and bare tiktok.com', 'https://m.tiktok.com/@ana/video/731', 'https://m.tiktok.com/@ana/video/731'],
    ['a vm. short link', 'https://vm.tiktok.com/ZMh1a2b3c/', 'https://vm.tiktok.com/ZMh1a2b3c/'],
    ['a vt. short link', 'https://vt.tiktok.com/ZSabc123/', 'https://vt.tiktok.com/ZSabc123/'],
    ['a /t/ short link', 'https://www.tiktok.com/t/ZT8abcdef/', 'https://www.tiktok.com/t/ZT8abcdef/'],
    ['typed without https', 'tiktok.com/@ana/video/731', 'tiktok.com/@ana/video/731'],
    ['the app\'s share text', 'Uită-te la clipul meu de la Beach, Please! 🔥 https://vm.tiktok.com/ZMh1a2b3c/ #glow', 'https://vm.tiktok.com/ZMh1a2b3c/'],
    ['in parentheses, with a full stop', `(${VIDEO}).`, VIDEO],
  ])('finds %s', (_, text, link) => expect(tiktokLinkIn(text)).toBe(link));

  it.each([
    ['nothing', ''],
    ['words only', 'am postat clipul aseară'],
    ['another site', 'https://www.instagram.com/reel/C1a2b3c4d5/'],
    ['a lookalike host', 'https://tiktok.com.evil.com/@ana/video/731'],
    ['another host ending in tiktok.com', 'https://eviltiktok.com/@ana/video/731'],
    ['user info before the host', 'https://tiktok.com@evil.com/@ana/video/731'],
    ['an odd port', 'https://www.tiktok.com:8443/@ana/video/731'],
    ['a profile', 'https://www.tiktok.com/@andra.cst'],
    ['a photo post', 'https://www.tiktok.com/@ana/photo/7312345678901234567'],
    ['a live', 'https://www.tiktok.com/@ana/live'],
    ['a text that is too long', `${VIDEO} ${'x'.repeat(2000)}`],
  ])('refuses %s', (_, text) => expect(tiktokLinkIn(text)).toBeNull());
});

describe('the requests', () => {
  it('sends the pasted text as it is, and unlinks by post id', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(async () => new Response(JSON.stringify({ id: 'p_1' }), { status: 201 }));
    vi.stubGlobal('fetch', fetchMock);
    await linkPost('clip 1', 'uite: https://vm.tiktok.com/ZMh1a2b3c/');
    fetchMock.mockImplementation(async () => new Response(null, { status: 204 }));
    await unlinkPost('clip 1', 'p_1');
    expect(fetchMock.mock.calls.map(([url, init]) => [url, init?.method, init?.body])).toEqual([
      ['/api/clips/clip%201/posts', 'POST', JSON.stringify({ url: 'uite: https://vm.tiktok.com/ZMh1a2b3c/' })],
      ['/api/clips/clip%201/posts/p_1', 'DELETE', undefined],
    ]);
  });
});

describe('the mocks follow the BE-06 contract', () => {
  const mocked = async (url: string, init: RequestInit = {}) => {
    const response = (await answerFromMocks(url, init, [...clipsMocks, ...postsMocks]))!;
    return { status: response.status, body: response.status === 204 ? null : await response.json() };
  };
  const post = (url: string) => ({ method: 'POST', body: JSON.stringify({ url }) });
  const READY = '/api/clips/fan_02_20261212-185600_6a7b8c';

  it('links, shows the post on the clip, refuses a second link, and unlinks', async () => {
    const linked = await mocked(`${READY}/posts`, post(`Clipul meu ${VIDEO}`));
    expect(linked).toMatchObject({ status: 201, body: { url: VIDEO, verified: false, checked: true, status: 'active' } });
    expect((await mocked(READY)).body.posts).toHaveLength(1);
    expect(await mocked(`${READY}/posts`, post(VIDEO))).toMatchObject({ status: 409, body: { code: 'already_linked' } });
    expect(await mocked(`${READY}/posts/${linked.body.id}`, { method: 'DELETE' })).toMatchObject({ status: 204 });
    expect((await mocked(READY)).body.posts).toHaveLength(0);
  });
  it.each([
    ['not a video', 'https://www.tiktok.com/@ana', 400, 'not_a_tiktok_video'],
    ['private or deleted', 'https://www.tiktok.com/@ana/video/7000000000000000404', 422, 'tiktok_video_unavailable'],
    ['TikTok not answering', 'https://www.tiktok.com/@ana/video/7000000000000000504', 504, 'tiktok_unreachable'],
  ])('answers %s with %i %s', async (_, url, status, code) => {
    expect(await mocked(`${READY}/posts`, post(url))).toMatchObject({ status, body: { code } });
  });
  it('refuses a clip that is not finished', async () => {
    expect(await mocked('/api/clips/fan_06_20261212-190000_a1b2c3/posts', post(VIDEO))).toMatchObject({ status: 409, body: { code: 'clip_not_finished' } });
  });
});
