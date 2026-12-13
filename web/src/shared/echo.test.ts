import { afterEach, describe, expect, it, vi } from 'vitest';
import { appliedText, proposeSettings, revertSettings, settingText, versionName, type EchoParams, type EchoVersion } from './echo';

afterEach(() => { vi.unstubAllGlobals(); });

const params: EchoParams = { hook_order: ['scream_drop', 'singing_chorus', 'cheering'], shot_beats: 3, target_duration_s: 15, official_share_at_drop: 0.2 };
const version = (extra: Partial<EchoVersion> = {}): EchoVersion => ({
  version: 2, params, simulated: true, applied_by: { display_name: 'Ana' }, applied_at: '2027-07-10T19:05:00Z', reverted_at: null, ...extra,
});
const answer = (status: number, body: unknown) => {
  const fetchMock = vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify(body), { status }));
  vi.stubGlobal('fetch', fetchMock);
  return fetchMock;
};

describe('settingText', () => {
  it('reads every setting in Romanian', () => {
    expect(settingText('hook_order', params)).toBe('țipătul de la drop › refrenul cântat › uralele');
    expect(settingText('shot_beats', params)).toBe('3 bătăi');
    expect(settingText('shot_beats', { ...params, shot_beats: 1 })).toBe('1 bătaie');
    expect(settingText('target_duration_s', params)).toBe('15 s');
    expect(settingText('official_share_at_drop', params)).toBe('cel mult 20%');
  });

  it('shows a kind of moment it does not know by its key', () => {
    expect(settingText('hook_order', { ...params, hook_order: ['laughing'] })).toBe('laughing');
  });
});

describe('versionName', () => {
  it('names version 0 as today\'s rules', () => {
    expect(versionName(0)).toBe('Versiunea 0 · regulile de azi');
    expect(versionName(3)).toBe('Versiunea 3');
  });
});

describe('appliedText', () => {
  it('says who applied it and when, in the festival\'s time', () => {
    expect(appliedText(version())).toBe('Aplicată de Ana la 10 iul., 22:05');
  });

  it('adds when it was reverted', () => {
    expect(appliedText(version({ reverted_at: '2027-07-10T19:35:00Z' }))).toBe('Aplicată de Ana la 10 iul., 22:05 · anulată la 10 iul., 22:35');
  });

  it('does not name a staff member without a name', () => {
    expect(appliedText(version({ applied_by: { display_name: null } }))).toBe('Aplicată de un membru al echipei la 10 iul., 22:05');
  });

  it('has nothing to say about today\'s rules, which nobody applied', () => {
    expect(appliedText(version({ version: 0, applied_by: null, applied_at: null }))).toBeNull();
  });
});

describe('asking the server', () => {
  it('sends the chosen data and festival', async () => {
    const fetchMock = answer(201, { version: 1, params, evidence: [], simulated: true });
    expect(await proposeSettings('simulated', 'beachplease')).toMatchObject({ version: 1, simulated: true });
    const [url, init] = fetchMock.mock.calls[0];
    expect(url).toBe('/api/staff/echo/proposals');
    expect(JSON.parse(String(init?.body))).toEqual({ source: 'simulated', festival: 'beachplease' });
  });

  it('lets 409 not_enough_data and nothing_to_revert through with their codes', async () => {
    answer(409, { detail: 'not enough', code: 'not_enough_data' });
    await expect(proposeSettings('real', null)).rejects.toMatchObject({ status: 409, code: 'not_enough_data' });
    answer(409, { detail: 'nothing', code: 'nothing_to_revert' });
    await expect(revertSettings()).rejects.toMatchObject({ status: 409, code: 'nothing_to_revert' });
  });
});
