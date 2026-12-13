import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { canStart, choirOpenPath, choirRunToFollow, coverageText, fetchChoirRuns, fetchCoverage, whyNotText, type Coverage } from './choir';
import { resetChoirMock } from './mocks/choir';
import { ApiError } from './api';

beforeEach(() => {
  vi.stubEnv('VITE_API_MOCKS', '1');
  sessionStorage.setItem('glow.mockSession', 'u_staff01');
  resetChoirMock();
});
afterEach(() => { vi.unstubAllEnvs(); vi.restoreAllMocks(); sessionStorage.clear(); });

describe('CHOIR coverage and runs', () => {
  it('counts eligible phones and explains why another was excluded', async () => {
    const found = await fetchCoverage('ev_1', { section: 'chorus' });
    expect(found).toMatchObject({ phones: 6, usable: 5, why_not: null });
    expect(canStart(found)).toBe(true);
    expect(coverageText(found)).toBe('5 telefoane acoperă refrenul · 1 telefon nu poate fi folosit');
  });
  it('refuses one phone and an empty interval before starting', async () => {
    const found = await fetchCoverage('ev_1', { from_s: 23, to_s: 25 });
    expect(canStart(found)).toBe(false);
    expect(whyNotText(found)).toBe('Doar un telefon a filmat intervalul 0:23–0:25.');
    await expect(choirRunToFollow('ev_1', { from_s: 23, to_s: 25 })).rejects.toMatchObject({ code: 'not_enough_phones' });
    await expect(fetchCoverage('ev_1', { from_s: 3, to_s: 3 })).rejects.toMatchObject({ code: 'bad_part' });
  });
  it('follows the same queued run on concurrent starts', async () => {
    const [first, second] = await Promise.all([choirRunToFollow('ev_1', { section: 'chorus' }), choirRunToFollow('ev_1', { section: 'chorus' })]);
    expect(first).toBe(second);
    expect((await fetchChoirRuns('ev_1')).filter((run) => run.id === first)).toHaveLength(1);
  });
  it('lists finished runs with private credits, result link and download', async () => {
    const [run] = await fetchChoirRuns('ev_1');
    expect(run.status).toBe('finished');
    expect(run.credits).toHaveLength(5);
    expect(run.credits.every((credit) => /^Fan \d+$/.test(credit.fan_label) && credit.tiktok === null && !JSON.stringify(credit).includes('@glow.ro'))).toBe(true);
    expect(run.download_url).toBe('/media/choir.mp4');
    expect(choirOpenPath('ev_1', run)).toBe('/result/choir_ev1_seed?choir=ev_1');
    expect(choirOpenPath('ev_1', { ...run, status: 'queued' })).toBe('/studio/choir_ev1_seed?choir=ev_1');
  });
  it('keeps API errors instead of treating every 409 as a running edit', async () => {
    vi.stubEnv('VITE_API_MOCKS', '0');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response(JSON.stringify({ code: 'choir_run_in_progress', detail: 'missing id' }), { status: 409 })));
    await expect(choirRunToFollow('ev_1', { section: 'chorus' })).rejects.toBeInstanceOf(ApiError);
    vi.unstubAllGlobals();
  });
  it('refuses fans on every staff endpoint', async () => {
    sessionStorage.setItem('glow.mockSession', 'u_fan001');
    await expect(fetchCoverage('ev_1', { section: 'chorus' })).rejects.toMatchObject({ status: 403 });
    await expect(fetchChoirRuns('ev_1')).rejects.toMatchObject({ status: 403 });
    await expect(choirRunToFollow('ev_1', { section: 'chorus' })).rejects.toMatchObject({ status: 403 });
  });
  it('reports an unknown event and an event with no phones', async () => {
    await expect(fetchChoirRuns('missing')).rejects.toMatchObject({ status: 404 });
    const none = await fetchCoverage('ev_6', { section: 'chorus' });
    expect(whyNotText(none)).toBe('Niciun telefon nu a filmat refrenul.');
    expect(canStart(none)).toBe(false);
  });
  it('respects a refusal even with two phones', () => {
    const coverage: Coverage = { part: { section: 'chorus', from_s: 14, to_s: 20, song: null, artist: null }, phones: 2, usable: 2, why_not: 'Niciun beat utilizabil.' };
    expect(canStart(coverage)).toBe(false);
    expect(whyNotText(coverage)).toBe('Niciun beat utilizabil.');
  });
});
