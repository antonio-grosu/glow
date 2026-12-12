import { afterEach, describe, expect, it } from 'vitest';
import { findMockClip } from './mocks/clips';
import { perksMocks } from './mocks/perks';
import { answerFromMocks } from './mocks';
import {
  badgeByFestival, badgesOf, forFestival, howToUnlock, needsTikTok, progressRatio, progressText, starsOf, stateOf,
  type LockedPerk, type MyPerks, type UnlockedPerk,
} from './perks';

const CLIP = 'fan_02_20261212-185600_6a7b8c';
const unlocked = (perk_id: string, extra: Partial<UnlockedPerk> = {}): UnlockedPerk => ({
  perk_id, festival: 'beachplease', kind: 'digital', effect: null, title: perk_id, description: '', code: null, demo: false, used_at: null,
  unlocked_at: '2027-07-10T20:00:00Z', from_clip_id: null, ...extra,
});
const locked = (perk_id: string, extra: Partial<LockedPerk> = {}): LockedPerk => ({
  perk_id, festival: 'beachplease', kind: 'festival', title: perk_id, description: '', rule: { type: 'staff_pick' }, progress: null, ...extra,
});
const mockedPerks = async (): Promise<MyPerks> => (await answerFromMocks('/api/me/perks', {}, perksMocks))!.json();

afterEach(() => { findMockClip(CLIP)!.posts.splice(0, Infinity); });

describe('progress', () => {
  it('reads nights and views in Romanian', () => {
    expect(progressText({ current: 2, target: 3, unit: 'nights' })).toBe('2 / 3 nopți');
    expect(progressText({ current: 4200, target: 50000, unit: 'views' })).toBe('4.200 / 50.000 vizualizări');
  });
  it('is a ratio between 0 and 1, and 0 without progress', () => {
    expect(progressRatio({ current: 1, target: 4, unit: 'nights' })).toBe(0.25);
    expect(progressRatio({ current: 9, target: 3, unit: 'nights' })).toBe(1);
    expect(progressRatio({ current: 0, target: 0, unit: 'views' })).toBe(0);
    expect(progressRatio(null)).toBe(0);
  });
  it('says how each rule unlocks, and that views need TikTok', () => {
    expect(howToUnlock({ type: 'nights', nights: 3 })).toBe('Clipuri GLOW din 3 nopți diferite ale festivalului.');
    expect(howToUnlock({ type: 'views_at_least', views: 50000 })).toBe('O postare legată ajunge la 50.000 de vizualizări.');
    expect([needsTikTok({ type: 'views_at_least', views: 1 }), needsTikTok({ type: 'first_post' })]).toEqual([true, false]);
  });
});

describe('stars', () => {
  const perks: MyPerks = {
    unlocked: [unlocked('badge'), unlocked('charge', { kind: 'festival', demo: true, code: 'Q7MZ-K29D' }), unlocked('fast', { kind: 'festival', used_at: '2027-07-10T19:05:00Z' })],
    locked: [locked('merch', { progress: { current: 1, target: 3, unit: 'nights' } }), locked('picked'), locked('crew'), locked('early')],
  };
  const stars = starsOf(perks);

  it('gives every perk one star, unlocked first, in its state', () => {
    expect(stars.map((s) => [s.perkId, s.state])).toEqual([
      ['badge', 'lit'], ['charge', 'demo'], ['fast', 'used'], ['merch', 'dim'], ['picked', 'dim'], ['crew', 'dim'], ['early', 'dim'],
    ]);
    expect(stars.find((s) => s.perkId === 'merch')!.ratio).toBeCloseTo(1 / 3);
  });
  it('keeps every star on the sky, away from the others, and in the same place every time', () => {
    for (const s of stars) expect(s.x >= 5 && s.x <= 95 && s.y >= 5 && s.y <= 95).toBe(true);
    for (const a of stars) for (const b of stars) if (a !== b) expect(Math.hypot(a.x - b.x, a.y - b.y)).toBeGreaterThan(8);
    expect(starsOf(perks)).toEqual(stars);
  });
  it('a redeemed code wins over DEMO, and DEMO over lit', () => {
    expect(stateOf(unlocked('x', { demo: true, used_at: '2027-07-10T19:05:00Z' }))).toBe('used');
    expect(stateOf(unlocked('x', { demo: true }))).toBe('demo');
  });
});

describe('badges and festivals', () => {
  const perks: MyPerks = {
    unlocked: [unlocked('bp-badge', { effect: 'badge', title: 'Creator BP' }), unlocked('bp-crew', { effect: 'badge', title: 'Crew BP' }),
      unlocked('g-badge', { effect: 'badge', festival: 'galaxia', title: 'Creator Galaxia' }), unlocked('bp-priority', { effect: 'priority_lane' })],
    locked: [locked('g-merch', { festival: 'galaxia' })],
  };
  it('lists the badges, and the first one of each festival', () => {
    expect(badgesOf(perks).map((b) => b.title)).toEqual(['Creator BP', 'Crew BP', 'Creator Galaxia']);
    expect(badgeByFestival(perks)).toEqual({ beachplease: 'Creator BP', galaxia: 'Creator Galaxia' });
  });
  it('keeps one festival\'s perks', () => {
    expect(forFestival(perks, 'galaxia')).toEqual({ unlocked: [perks.unlocked[2]], locked: [perks.locked[0]] });
  });
});

describe('the mocks follow the BE-09 contract', () => {
  it('lights the first_post perks once a post is linked, the festival one as DEMO', async () => {
    const before = await mockedPerks();
    expect(before.unlocked.map((p) => p.perk_id)).toEqual(['bp-fastlane']);
    findMockClip(CLIP)!.posts.push({ id: 'p_1', clip_id: CLIP, origin: 'glow', festival: 'beachplease', platform: 'tiktok', url: '', video_id: '1', author_name: null, title: null, thumbnail_url: null, verified: false, demo_verified: false, checked: true, status: 'active', linked_at: '2027-07-10T21:00:00Z' });
    const after = await mockedPerks();
    expect(after.unlocked.map((p) => [p.perk_id, p.demo, p.from_clip_id])).toEqual([
      ['bp-badge', false, CLIP], ['bp-priority', false, CLIP], ['bp-charge', true, CLIP], ['bp-fastlane', false, CLIP],
    ]);
    expect(after.locked.find((p) => p.perk_id === 'bp-earlybird')!.progress).toEqual({ current: 8634, target: 50000, unit: 'views' });
  });
});
