import { afterEach, describe, expect, it, vi } from 'vitest';
import { appliedText, groupsText, historyText, proposeSettings, revertSettings, settingText, versionName, type EchoParams, type EchoVersion } from './echo';

afterEach(() => { vi.unstubAllGlobals(); });

const params: EchoParams = { hook_order: ['scream_drop', 'singing_chorus', 'cheering'], shot_beats: 3, target_duration_s: 15, official_share_at_drop: 0.2 };
const version = (extra: Partial<EchoVersion> = {}): EchoVersion => ({
  version: 2, params, simulated: true, applied_by: { display_name: 'Ana' }, applied_at: '2027-07-10T19:05:00Z', ...extra,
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

  it("reads version 0's nulls as today's rules instead of crashing (BE-27 sends hook_order and target null)", () => {
    const v0: EchoParams = { hook_order: null, shot_beats: 2, target_duration_s: null, official_share_at_drop: 0.4 };
    expect(settingText('hook_order', v0)).toBe('regula de azi: cel mai puternic moment');
    expect(settingText('target_duration_s', v0)).toBe('regula de azi: cât cer momentele fanului');
    expect(settingText('shot_beats', v0)).toBe('2 bătăi');
    expect(settingText('official_share_at_drop', v0)).toBe('cel mult 40%');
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

  it('reads a history line, apply or revert, from the real log shape', () => {
    const item = { version: 2, action: 'revert' as const, at: '2027-07-10T19:35:00Z', by: { id: 'u1', display_name: 'Ana' }, simulated: true, params };
    expect(historyText(item)).toBe('Anulată de Ana la 10 iul., 22:35');
    expect(historyText({ ...item, action: 'apply', at: '2027-07-10T19:05:00Z' })).toBe('Aplicată de Ana la 10 iul., 22:05');
  });

  it('names the compared groups by their labels', () => {
    expect(groupsText({ setting: 'shot_beats', groups: [{ value: '1–2 s', label: '1–2 s', n: 10, vs_overall: 1.2 }, { value: '2–4 s', label: '2–4 s', n: 9, vs_overall: 0.9 }], n: null, vs_overall: null, sentence: '' })).toBe('1–2 s · 2–4 s');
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

  it('names the version it reverts, so two staff at once undo one version', async () => {
    const fetchMock = answer(200, { active: 0 });
    await revertSettings(2);
    expect(JSON.parse(String(fetchMock.mock.calls[0][1]?.body))).toEqual({ version: 2 });
  });
});
