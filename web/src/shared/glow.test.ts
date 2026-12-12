import { afterEach, describe, expect, it, vi } from 'vitest';
import { highestLevelShown, LEVELS, levelFor, levelOf, markCelebrated, notCelebrated, questsOf, rememberLevel, seenPerks } from './glow';
import type { LockedPerk, MyPerks, UnlockedPerk } from './perks';

afterEach(() => { localStorage.clear(); vi.restoreAllMocks(); });

const unlocked = (perk_id: string, extra: Partial<UnlockedPerk> = {}): UnlockedPerk => ({
  perk_id, festival: 'beachplease', kind: 'digital', effect: null, title: perk_id, description: '', code: null, demo: false, used_at: null,
  unlocked_at: '2027-07-10T20:00:00Z', from_clip_id: null, ...extra,
});
const locked = (perk_id: string, rule: LockedPerk['rule'], extra: Partial<LockedPerk> = {}): LockedPerk => ({
  perk_id, festival: 'beachplease', kind: 'festival', title: perk_id, description: '', rule, progress: null, ...extra,
});
const perks = (u: UnlockedPerk[], l: LockedPerk[] = []): MyPerks => ({ unlocked: u, locked: l });

describe('levels', () => {
  it('goes up at the thresholds', () => {
    expect([0, 1, 2, 3, 5, 6, 40].map((n) => LEVELS[levelFor(n)].name)).toEqual(['Scânteie', 'Licurici', 'Licurici', 'Stea', 'Stea', 'Supernova', 'Supernova']);
  });
  it('never counts DEMO perks', () => {
    expect(levelOf(perks([unlocked('a', { demo: true }), unlocked('b', { demo: true })]), 0).level.name).toBe('Scânteie');
  });
  it('says how many perks to the next level, and nothing after the last', () => {
    expect(levelOf(perks([unlocked('a')]), 0)).toMatchObject({ level: { name: 'Licurici' }, next: { name: 'Stea' }, toNext: 2 });
    expect(levelOf(perks(Array.from({ length: 6 }, (_, i) => unlocked(`p${i}`))), 0)).toMatchObject({ next: null, toNext: 0 });
  });
  it('never goes down below the highest level shown, even with fewer perks', () => {
    rememberLevel('u_ana', 2);
    rememberLevel('u_ana', 1);
    expect(highestLevelShown('u_ana')).toBe(2);
    expect(levelOf(perks([]), highestLevelShown('u_ana')).level.name).toBe('Stea');
  });
});

describe('tonight\'s quests', () => {
  const all = perks([], [
    locked('badge', { type: 'first_post' }), locked('charge', { type: 'first_post' }), locked('picked', { type: 'staff_pick' }),
    locked('crew', { type: 'crew_edit' }), locked('merch', { type: 'nights', nights: 3 }, { progress: { current: 1, target: 3, unit: 'nights' } }),
    locked('early', { type: 'views_at_least', views: 50000 }), locked('galaxia', { type: 'first_post' }, { festival: 'galaxia' }),
  ]);
  it('gives at most 3, one per rule, each listing what it unlocks, only for this festival', () => {
    const { quests } = questsOf(all, 'beachplease', { tiktokConnected: false });
    expect(quests.map((q) => [q.text, q.unlocks])).toEqual([
      ['Postează un clip GLOW pe TikTok și leagă postarea.', ['badge', 'charge']],
      ['Faceți primul clip combinat în crew-ul vostru.', ['crew']],
      ['Clipuri GLOW din 3 nopți (ai 1).', ['merch']],
    ]);
  });
  it('turns a staff pick into a surprise, never a quest', () => {
    const { quests, surprise } = questsOf(perks([], [locked('picked', { type: 'staff_pick' })]), 'beachplease', { tiktokConnected: false });
    expect([quests, surprise]).toEqual([[], true]);
  });
  it('asks for views only once TikTok is connected', () => {
    const viewsOnly = perks([], [locked('early', { type: 'views_at_least', views: 50000 })]);
    expect(questsOf(viewsOnly, 'beachplease', { tiktokConnected: false }).quests).toEqual([]);
    expect(questsOf(viewsOnly, 'beachplease', { tiktokConnected: true }).quests[0].text).toBe('O postare legată ajunge la 50.000 de vizualizări.');
  });
});

describe('one celebration per perk', () => {
  const two = perks([unlocked('later', { unlocked_at: '2027-07-10T22:00:00Z' }), unlocked('first', { unlocked_at: '2027-07-10T21:00:00Z' })]);
  it('celebrates the new perks together, oldest first, then never again', () => {
    expect(notCelebrated(two, seenPerks('u_ana')).map((p) => p.perk_id)).toEqual(['first', 'later']);
    markCelebrated('u_ana', ['first', 'later']);
    expect(notCelebrated(two, seenPerks('u_ana'))).toEqual([]);
    expect(notCelebrated(perks([...two.unlocked, unlocked('new')]), seenPerks('u_ana')).map((p) => p.perk_id)).toEqual(['new']);
  });
  it('still celebrates once per tab when the storage is blocked', () => {
    vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => { throw new DOMException('blocked', 'SecurityError'); });
    vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => { throw new DOMException('blocked', 'SecurityError'); });
    const fresh = perks([unlocked('tab-a'), unlocked('tab-b')]);
    markCelebrated('u_ana', ['tab-a']);
    expect(notCelebrated(fresh, seenPerks('u_ana')).map((p) => p.perk_id)).toEqual(['tab-b']);
  });
  it('treats unreadable saved data as nothing celebrated', () => {
    localStorage.setItem('glow.seenPerks.u_ana', '{not json');
    expect(seenPerks('u_ana').size).toBe(0);
  });
});

describe('per fan on a shared device (the demo laptop)', () => {
  it('a second fan gets their own celebration and their own level', () => {
    const badge = perks([unlocked('bp-badge')]);
    markCelebrated('u_ana', ['bp-badge']);
    rememberLevel('u_ana', 3);
    expect(notCelebrated(badge, seenPerks('u_bogdan')).map((p) => p.perk_id)).toEqual(['bp-badge']);
    expect(levelOf(perks([]), highestLevelShown('u_bogdan')).level.name).toBe('Scânteie');
  });
});
