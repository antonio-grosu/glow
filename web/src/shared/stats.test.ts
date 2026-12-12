import { afterEach, describe, expect, it, vi } from 'vitest';
import { answerFromMocks } from './mocks';
import { statsMocks } from './mocks/stats';
import { refreshPostStats, sourceLabel, trendPath, updatedAgo } from './stats';

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const NOW = Date.parse('2026-12-12T18:00:00Z');
const ago = (ms: number) => new Date(NOW - ms).toISOString();

describe('updatedAgo', () => {
  it.each([
    [0, 'actualizat chiar acum'], [59_000, 'actualizat chiar acum'], [60_000, 'actualizat acum 1 min'], [14 * 60_000 + 59_000, 'actualizat acum 14 min'],
    [60 * 60_000, 'actualizat acum 1 h'], [23 * 3600_000, 'actualizat acum 23 h'], [24 * 3600_000, 'actualizat acum 1 zi'], [3 * 24 * 3600_000, 'actualizat acum 3 zile'],
  ])('%i ms ago → %s', (ms, text) => expect(updatedAgo(ago(ms), NOW)).toBe(text));
  it('never says a negative time when the server clock is ahead', () => expect(updatedAgo(ago(-90_000), NOW)).toBe('actualizat chiar acum'));
});

describe('sourceLabel', () => {
  it('names TikTok, and labels everything else simulat', () => {
    expect(sourceLabel('tiktok')).toBe('TikTok');
    expect(sourceLabel('simulated')).toBe('simulat');
  });
});

describe('trendPath', () => {
  it('draws nothing without snapshots', () => expect(trendPath([], 120, 28)).toBeNull());
  it('draws a level line for one snapshot or flat views', () => {
    expect(trendPath([{ views: 5 }], 120, 28)).toBe('M0.0,14.0 L120.0,14.0');
    expect(trendPath([{ views: 5 }, { views: 5 }], 120, 28)).toBe('M0.0,14.0 L120.0,14.0');
  });
  it('puts the lowest views at the bottom and the highest at the top, and shows a drop as it is', () => {
    expect(trendPath([{ views: 100 }, { views: 300 }, { views: 200 }], 120, 28)).toBe('M0.0,28.0 L60.0,0.0 L120.0,14.0');
  });
});

describe('refreshPostStats', () => {
  it('turns 429 refresh_too_soon into the seconds to wait', async () => {
    vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ detail: 'later', code: 'refresh_too_soon', retry_after_s: 42 }), { status: 429 })));
    expect(await refreshPostStats('c', 'p')).toEqual({ kind: 'too_soon', retryAfterS: 42 });
  });
  it('lets any other error through', async () => {
    vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ detail: 'no', code: 'not_found' }), { status: 404 })));
    await expect(refreshPostStats('c', 'p')).rejects.toMatchObject({ status: 404 });
  });
});

describe('the mocks follow the BE-07 contract', () => {
  it('answers 404 for a post that is not linked, and totals of 0 without posts', async () => {
    expect((await answerFromMocks('/api/clips/x/posts/p_1/stats', {}, statsMocks))!.status).toBe(404);
    expect(await (await answerFromMocks('/api/me/stats', {}, statsMocks))!.json()).toEqual({ posts: 0, views: 0, likes: 0, comments: 0, shares: 0, simulated: false });
  });
});
