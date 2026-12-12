/**
 * BE-09 before its endpoint exists: GET /api/me/perks for Beach, Please!, with the titles and texts of data/perks.json.
 * Linking a first post on a mock clip unlocks the first_post perks (the badge and the priority lane, and the phone-charge
 * code as DEMO: every festival perk is a placeholder until the festival approves it). The fast-lane code is seeded as
 * already redeemed, so "folosit" can be seen. Galaxia has no catalogue, for "Perks în curând".
 */
import type { Badge, LockedPerk, MyPerks, Rule, UnlockedPerk } from '../perks';
import { mockClips } from './clips';
import type { MockRoute } from '.';

interface Entry { id: string; kind: 'digital' | 'festival'; effect: UnlockedPerk['effect']; rule: Rule; title: string; description: string }

const CATALOGUE: Entry[] = [
  { id: 'bp-badge', kind: 'digital', effect: 'badge', rule: { type: 'first_post' }, title: 'Creator Beach, Please! 2027', description: 'Insigna de creator apare pe profilul tău și pe clipurile tale GLOW. Se adaugă automat.' },
  { id: 'bp-priority', kind: 'digital', effect: 'priority_lane', rule: { type: 'first_post' }, title: 'Bandă prioritară', description: 'Tot restul nopții, clipurile pe care le încarci intră primele la editare. Se aplică automat.' },
  { id: 'bp-picked', kind: 'digital', effect: 'staff_pick_credit', rule: { type: 'staff_pick' }, title: 'Ales de festival', description: 'Echipa festivalului ți-a ales clipul pentru repostare. Clipul primește eticheta „Ales de festival”, iar la repostare apari cu @-ul tău de TikTok.' },
  { id: 'bp-crew', kind: 'digital', effect: 'badge', rule: { type: 'crew_edit' }, title: 'Crew Beach, Please! 2027', description: 'Insignă pentru fiecare membru al crew-ului, după primul vostru clip combinat din unghiurile tuturor. Se adaugă automat.' },
  { id: 'bp-charge', kind: 'festival', effect: null, rule: { type: 'first_post' }, title: 'Încărcare gratuită a telefonului', description: 'O încărcare gratuită la standul de încărcare al festivalului. Arată codul la stand.' },
  { id: 'bp-fastlane', kind: 'festival', effect: null, rule: { type: 'staff_pick' }, title: 'Intrare pe banda rapidă', description: 'A doua zi intri la festival pe banda rapidă. Arată codul la intrare.' },
  { id: 'bp-merch', kind: 'festival', effect: null, rule: { type: 'nights', nights: 3 }, title: 'Reducere de 20% la merch', description: '20% reducere la standul oficial de merch al festivalului. Arată codul la stand.' },
  { id: 'bp-earlybird', kind: 'festival', effect: null, rule: { type: 'views_at_least', views: 50000 }, title: 'Cod early-bird pentru ediția următoare', description: 'Acces la biletele early-bird pentru ediția următoare a festivalului. Folosești codul când îți cumperi biletul.' },
];

const CODES: Record<string, string> = { 'bp-charge': 'Q7MZ-K29D', 'bp-fastlane': 'XN4P-8W2R' };
const SEEDED_USED = { 'bp-fastlane': { used_at: '2027-07-10T19:05:00Z', unlocked_at: '2027-07-09T23:30:00Z', from_clip_id: 'fan_02_20261212-185600_6a7b8c' } };

function myPerks(): MyPerks {
  const firstPost = mockClips.find((c) => c.posts.length);
  const unlocked: UnlockedPerk[] = [];
  const locked: LockedPerk[] = [];
  for (const entry of CATALOGUE) {
    const base = { perk_id: entry.id, festival: 'beachplease' as const, kind: entry.kind, title: entry.title, description: entry.description };
    const seeded = SEEDED_USED[entry.id as keyof typeof SEEDED_USED];
    if (seeded) unlocked.push({ ...base, effect: entry.effect, code: CODES[entry.id], demo: false, ...seeded });
    else if (entry.rule.type === 'first_post' && firstPost) {
      unlocked.push({ ...base, effect: entry.effect, code: CODES[entry.id] ?? null, demo: entry.kind === 'festival', used_at: null, unlocked_at: firstPost.posts[0].linked_at, from_clip_id: firstPost.id });
    } else {
      const progress = entry.rule.type === 'nights' ? { current: 1, target: entry.rule.nights!, unit: 'nights' as const }
        : entry.rule.type === 'views_at_least' ? { current: firstPost ? 8634 : 0, target: entry.rule.views!, unit: 'views' as const } : null;
      locked.push({ ...base, rule: entry.rule, progress });
    }
  }
  return { unlocked, locked };
}

export const mockBadges = (): Badge[] => myPerks().unlocked.filter((p) => p.effect === 'badge').map(({ perk_id, title }) => ({ perk_id, title }));

export const perksMocks: MockRoute[] = [
  { method: 'GET', path: '/api/me/perks', answer: () => ({ body: myPerks() }) },
];
