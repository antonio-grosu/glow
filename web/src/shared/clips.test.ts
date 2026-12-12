import { afterEach, describe, expect, it, vi } from 'vitest';
import { runFor } from './backend';
import { appendPage, badgeOf, canRetry, fetchClips, isPlaceholderClip, retryClip, titleOf, whenOf, withUpdates, type ClipSummary } from './clips';
import { answerFromMocks } from './mocks';
import { clipsMocks } from './mocks/clips';

vi.mock('./upload', () => ({ uploadFile: vi.fn().mockResolvedValue({ id: 'new_run', event: null, recorded_at: null, recorded_at_source: null }) }));
afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const clip = (id: string, extra: Partial<ClipSummary> = {}) => ({ id, status: 'finished', ok: true, ...extra }) as ClipSummary;
const mocked = async (url: string) => (await answerFromMocks(url, {}, clipsMocks))!.json();

describe('badgeOf', () => {
  it.each([
    ['queued', null, 'working'], ['processing', null, 'working'], ['finished', true, 'ready'], ['finished', false, 'failed'], ['failed', null, 'failed'],
  ] as const)('%s with ok=%s is %s', (status, ok, badge) => expect(badgeOf({ status, ok })).toBe(badge));
  it('lets only a failed run be sent again, not an edit that broke the rules', () => {
    expect(canRetry(clip('a', { status: 'failed', ok: null }))).toBe(true);
    expect(canRetry(clip('b', { ok: false }))).toBe(false);
  });
});

describe('pages', () => {
  it('asks for 50 clips, then the ones after the cursor', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(async () => new Response(JSON.stringify({ clips: [], next: null })));
    vi.stubGlobal('fetch', fetchMock);
    await fetchClips();
    await fetchClips('fan_01_x');
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['/api/clips?limit=50', '/api/clips?limit=50&before=fan_01_x']);
  });
  it('walks the mocked list page by page, newest first, to the end', async () => {
    const first = await mocked('/api/clips?limit=4');
    const second = await mocked(`/api/clips?limit=4&before=${first.next}`);
    expect(first.clips).toHaveLength(4);
    expect(second).toMatchObject({ next: null });
    expect(appendPage(first.clips, second.clips).map((c: ClipSummary) => c.status)).toEqual(['processing', 'queued', 'failed', 'finished', 'finished', 'finished']);
  });
  it('keeps a clip once when it shows up on two pages', () => {
    expect(appendPage([clip('a'), clip('b')], [clip('b'), clip('c')]).map((c) => c.id)).toEqual(['a', 'b', 'c']);
  });
  it('replaces the polled clips and keeps the rest', () => {
    const updated = withUpdates([clip('a', { status: 'processing' }), clip('b')], [clip('a')]);
    expect(updated.map((c) => c.status)).toEqual(['finished', 'finished']);
  });
});

describe('follow mode', () => {
  const follow = { id: 'fan_01_20261212-163309_d9cbed', event: null, recorded_at: null, recorded_at_source: null };
  it('follows a clip already on the server without uploading anything', async () => {
    const fetchMock = vi.fn<typeof fetch>();
    vi.stubGlobal('fetch', fetchMock);
    expect(await runFor(follow.id, '/api/clips/x/original', 0, follow)).toBe(follow);
    expect(fetchMock).not.toHaveBeenCalled();
  });
  const answering = (status: string) => vi.fn<typeof fetch>().mockImplementation(async (url) => (String(url).endsWith('/retry')
    ? new Response(JSON.stringify({ id: follow.id }), { status: 202 })
    : new Response(JSON.stringify({ id: follow.id, status }))));
  it('sends a failed followed clip again on a new attempt', async () => {
    const fetchMock = answering('failed');
    vi.stubGlobal('fetch', fetchMock);
    expect(await runFor(follow.id, '/api/clips/x/original', 1, follow)).toBe(follow);
    expect(fetchMock).toHaveBeenCalledWith(`/api/runs/${follow.id}/retry`, { method: 'POST', credentials: 'same-origin' });
  });
  it('only follows again a clip that did not fail (a lost connection)', async () => {
    const fetchMock = answering('processing');
    vi.stubGlobal('fetch', fetchMock);
    expect(await runFor(follow.id, '/api/clips/x/original', 1, follow)).toBe(follow);
    expect(fetchMock.mock.calls.map(([url]) => url)).toEqual([`/api/clips/${follow.id}`]);
  });
  it('tells server clips from the placeholder ones', () => {
    expect(['fan_01', 'fan_04', 'choir'].map(isPlaceholderClip)).toEqual([true, true, true]);
    expect(isPlaceholderClip(follow.id)).toBe(false);
  });
  it('still uploads a placeholder clip that is not followed', async () => {
    vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(new Response(new Blob(['video']))));
    expect((await runFor('fan_01', '/media/fan_01.mp4', 0, null)).id).toBe('new_run');
  });
});

describe('retry', () => {
  it('turns 409 not_failed into an error with its code', async () => {
    vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify({ detail: 'did not fail', code: 'not_failed' }), { status: 409 })));
    await expect(retryClip('x')).rejects.toMatchObject({ status: 409, code: 'not_failed' });
  });
});

describe('what a card shows', () => {
  it('names the song when SYNC is sure, else the file', () => {
    expect(titleOf({ original_name: 'IMG_0001.MOV', sync: { status: 'ok', artist: 'Yeat', song: 'Talk', section: 'chorus' } })).toBe('«Talk» · Yeat');
    expect(titleOf({ original_name: 'IMG_0001.MOV', sync: { status: 'unsure', artist: 'Yeat', song: 'Talk', section: null } })).toBe('IMG_0001.MOV');
  });
  it('shows when it was filmed in Romanian time, else when it was uploaded', () => {
    expect(whenOf({ recorded_at: '2026-07-09T21:41:00Z', created_at: '2026-12-12T16:00:00Z' })).toBe('10 iul. · 00:41');
    expect(whenOf({ recorded_at: null, created_at: '2026-12-12T16:00:00Z' })).toBe('12 dec. · 18:00');
  });
});
