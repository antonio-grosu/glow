/**
 * Perks (BE-09, US-07): what posting GLOW clips unlocks, drawn as stars on the festival's sky. Digital perks are
 * applied by GLOW (a badge, the priority lane, the staff-pick credit); festival perks are codes staff redeem once.
 * A DEMO perk (a placeholder the festival has not approved, or views GLOW cannot trust) is shown but never redeemed.
 */
import { getJson } from './api';
import type { FestivalId } from './data';

export type PerkKind = 'digital' | 'festival';
export type PerkEffect = 'badge' | 'priority_lane' | 'staff_pick_credit' | null;
export type RuleType = 'first_post' | 'staff_pick' | 'crew_edit' | 'nights' | 'views_at_least';

export interface Rule { type: RuleType; nights?: number; views?: number }
export interface Progress { current: number; target: number; unit: 'nights' | 'views' }

export interface UnlockedPerk {
  perk_id: string;
  festival: FestivalId;
  kind: PerkKind;
  effect: PerkEffect;
  title: string;
  description: string;
  code: string | null;
  demo: boolean;
  used_at: string | null;
  unlocked_at: string;
  from_clip_id: string | null;
}

export interface LockedPerk {
  perk_id: string;
  festival: FestivalId;
  kind: PerkKind;
  title: string;
  description: string;
  rule: Rule;
  progress: Progress | null;
}

export interface MyPerks { unlocked: UnlockedPerk[]; locked: LockedPerk[] }
export interface Badge { perk_id: string; title: string }

export type StarState = 'lit' | 'demo' | 'used' | 'dim';
export interface Star { perkId: string; title: string; state: StarState; ratio: number; x: number; y: number }

export const fetchMyPerks = () => getJson<MyPerks>('/api/me/perks');

export function forFestival(perks: MyPerks, festival: FestivalId): MyPerks {
  return { unlocked: perks.unlocked.filter((p) => p.festival === festival), locked: perks.locked.filter((p) => p.festival === festival) };
}

export const badgesOf = (perks: MyPerks): Badge[] =>
  perks.unlocked.filter((p) => p.effect === 'badge').map(({ perk_id, title }) => ({ perk_id, title }));

/** The first badge unlocked for each festival, by festival id. */
export const badgeByFestival = (perks: MyPerks): Record<string, string> =>
  Object.fromEntries(perks.unlocked.filter((p) => p.effect === 'badge').reverse().map((p) => [p.festival, p.title]));

const NUMBER = new Intl.NumberFormat('ro-RO');
const UNIT_WORD = { nights: 'nopți', views: 'vizualizări' } as const;

/** "2 / 3 nopți", "4.200 / 50.000 vizualizări". */
export const progressText = ({ current, target, unit }: Progress) => `${NUMBER.format(current)} / ${NUMBER.format(target)} ${UNIT_WORD[unit]}`;

export const progressRatio = (progress: Progress | null) => (progress && progress.target > 0 ? Math.min(1, progress.current / progress.target) : 0);

/** How a locked perk is unlocked, in the fan's words. */
export function howToUnlock(rule: Rule): string {
  switch (rule.type) {
    case 'first_post': return 'Leagă prima postare TikTok a unui clip GLOW de la acest festival.';
    case 'staff_pick': return 'Echipa festivalului îți alege un clip pentru repostare.';
    case 'crew_edit': return 'Faceți primul clip combinat în crew-ul tău.';
    case 'nights': return `Clipuri GLOW din ${rule.nights ?? '?'} nopți diferite ale festivalului.`;
    case 'views_at_least': return `O postare legată ajunge la ${NUMBER.format(rule.views ?? 0)} de vizualizări.`;
  }
}

/** Views are trusted only from a connected TikTok account (US-06); until then a views perk can only unlock as DEMO. */
export const needsTikTok = (rule: Rule) => rule.type === 'views_at_least';

export function stateOf(perk: UnlockedPerk): StarState {
  if (perk.used_at) return 'used';
  return perk.demo ? 'demo' : 'lit';
}

const GOLDEN_ANGLE = Math.PI * (3 - Math.sqrt(5));

/**
 * One star per perk on a 100 × 100 sky, unlocked first, in a sunflower spiral from the centre: the same perks always
 * land in the same places, and no two stars overlap.
 */
export function starsOf(perks: MyPerks): Star[] {
  const all = [
    ...perks.unlocked.map((p) => ({ perkId: p.perk_id, title: p.title, state: stateOf(p), ratio: 1 })),
    ...perks.locked.map((p) => ({ perkId: p.perk_id, title: p.title, state: 'dim' as const, ratio: progressRatio(p.progress) })),
  ];
  const spread = 40 / Math.sqrt(Math.max(all.length, 1));
  return all.map((star, i) => {
    const radius = spread * Math.sqrt(i + 0.5);
    const angle = i * GOLDEN_ANGLE;
    return { ...star, x: round(50 + radius * Math.cos(angle)), y: round(50 + radius * Math.sin(angle)) };
  });
}

const round = (n: number) => Math.round(n * 10) / 10;
