/**
 * The game layer on top of the perks (US-19), computed in the app from BE-09's data: the fan's glow level, tonight's
 * quests, and which unlocks are new since the last visit. No random rewards, no streaks that can be lost, no
 * countdowns, no leaderboard, no notifications (US-19, out of scope).
 */
import type { FestivalId } from './data';
import type { LockedPerk, MyPerks, RuleType } from './perks';

/** Placeholder thresholds for the team to set: how many real (non-DEMO) unlocked perks each level needs. */
export const LEVELS = [
  { name: 'Scânteie', perks: 0 },
  { name: 'Licurici', perks: 1 },
  { name: 'Stea', perks: 3 },
  { name: 'Supernova', perks: 6 },
] as const;
export type Level = (typeof LEVELS)[number];

export const MAX_QUESTS = 3;
const QUEST_RULES: RuleType[] = ['first_post', 'nights', 'crew_edit'];
const levelKey = (userId: string) => `glow.level.${userId}`;
const seenKey = (userId: string) => `glow.seenPerks.${userId}`;

export const realUnlocks = (perks: MyPerks) => perks.unlocked.filter((p) => !p.demo).length;

export function levelFor(unlocks: number): number {
  return LEVELS.reduce((reached, level, i) => (unlocks >= level.perks ? i : reached), 0);
}

export interface LevelView { level: Level; index: number; next: Level | null; toNext: number }

/** The level shown: from the real unlocks, but never below the highest level shown before on this device. */
export function levelOf(perks: MyPerks, highestShown: number): LevelView {
  const unlocks = realUnlocks(perks);
  const index = Math.max(levelFor(unlocks), Math.min(highestShown, LEVELS.length - 1));
  const next = LEVELS[index + 1] ?? null;
  return { level: LEVELS[index], index, next, toNext: next ? Math.max(0, next.perks - unlocks) : 0 };
}

export interface Quest { key: string; text: string; unlocks: string[] }

const NUMBER = new Intl.NumberFormat('ro-RO');

const QUEST_TEXT: Record<string, (perk: LockedPerk) => string> = {
  first_post: () => 'Postează un clip GLOW pe TikTok și leagă postarea.',
  nights: (p) => `Clipuri GLOW din ${p.rule.nights} nopți${p.progress ? ` (ai ${p.progress.current})` : ''}.`,
  crew_edit: () => 'Faceți primul clip combinat în crew-ul vostru.',
  views_at_least: (p) => `O postare legată ajunge la ${NUMBER.format(p.rule.views ?? 0)} de vizualizări.`,
};

/**
 * "Misiunile serii": at most 3 things the fan can do tonight, from the festival's locked perks. One quest per rule
 * (and target), listing every perk it unlocks. Views quests only once TikTok is connected (US-06): simulated views
 * never unlock a real perk. A staff pick cannot be asked for, so it is a surprise, not a quest.
 */
export function questsOf(perks: MyPerks, festival: FestivalId, { tiktokConnected }: { tiktokConnected: boolean }): { quests: Quest[]; surprise: boolean } {
  const locked = perks.locked.filter((p) => p.festival === festival);
  const actionable = locked.filter((p) => QUEST_RULES.includes(p.rule.type) || (tiktokConnected && p.rule.type === 'views_at_least'));
  const byKey = new Map<string, Quest>();
  for (const perk of actionable) {
    const key = `${perk.rule.type}:${perk.rule.nights ?? perk.rule.views ?? ''}`;
    const quest = byKey.get(key) ?? { key, text: QUEST_TEXT[perk.rule.type](perk), unlocks: [] };
    quest.unlocks.push(perk.title);
    byKey.set(key, quest);
  }
  return { quests: [...byKey.values()].slice(0, MAX_QUESTS), surprise: locked.some((p) => p.rule.type === 'staff_pick') };
}

/** The unlocked perks not celebrated yet, in the order they were unlocked. */
export const notCelebrated = (perks: MyPerks, seen: ReadonlySet<string>) =>
  perks.unlocked.filter((p) => !seen.has(p.perk_id)).sort((a, b) => a.unlocked_at.localeCompare(b.unlocked_at));

const memory = new Map<string, string>();

function read(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return memory.get(key) ?? null;
  }
}

function write(key: string, value: string): void {
  memory.set(key, value);
  try {
    localStorage.setItem(key, value);
  } catch {
    return;
  }
}

/** The perks this user has already seen celebrated on this device (another fan on the same device has their own). When storage is blocked, this tab remembers them instead. */
export function seenPerks(userId: string): Set<string> {
  const raw = read(seenKey(userId));
  try {
    const ids: unknown = raw ? JSON.parse(raw) : [];
    return new Set(Array.isArray(ids) ? ids.filter((id): id is string => typeof id === 'string') : []);
  } catch {
    return new Set();
  }
}

export const markCelebrated = (userId: string, ids: Iterable<string>) => write(seenKey(userId), JSON.stringify([...new Set([...seenPerks(userId), ...ids])]));

export const highestLevelShown = (userId: string) => Number(read(levelKey(userId))) || 0;
export const rememberLevel = (userId: string, index: number) => { if (index > highestLevelShown(userId)) write(levelKey(userId), String(index)); };
