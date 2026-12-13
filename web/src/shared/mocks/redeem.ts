/**
 * BE-19 before it exists: perk codes for the mock staff account (staff@glow.ro), kept in memory until the page
 * reloads. K7Q29MZD is valid, XN4P8W2R already used, Q7MZK29D a DEMO code; any other code is invalid. At most 30
 * checks a minute, then 429 too_many_checks, as on the server. A fan gets 403.
 */
import type { CodeCheck } from '../redeem';
import type { MockAnswer, MockRoute } from '.';

const LIMIT = 30;
const checks: number[] = [];
const perk = (perk_id: string, title: string) => ({ perk_id, title, festival: 'beachplease' as const });
const codes: Record<string, CodeCheck> = {
  K7Q29MZD: { code: 'K7Q29MZD', perk: perk('bp-merch', 'Reducere de 20% la merch'), status: 'valid', used_at: null, used_by: null },
  XN4P8W2R: { code: 'XN4P8W2R', perk: perk('bp-fastlane', 'Intrare pe banda rapidă'), status: 'used', used_at: '2027-07-10T19:05:00Z', used_by: { display_name: 'Mihai' } },
  Q7MZK29D: { code: 'Q7MZK29D', perk: perk('bp-charge', 'Încărcare gratuită a telefonului'), status: 'demo', used_at: null, used_by: null },
};

const error = (status: number, code: string, detail: string, extra: object = {}): MockAnswer => ({ status, body: { ...extra, detail, code } });

function gate(): MockAnswer | null {
  if (sessionStorage.getItem('glow.mockSession') !== 'u_staff01') return error(403, 'forbidden', 'only festival staff can do this');
  const now = Date.now();
  while (checks.length && now - checks[0] > 60_000) checks.shift();
  if (checks.length >= LIMIT) return error(429, 'too_many_checks', 'too many code checks: try again in 60 s', { retry_after_s: 60 });
  checks.push(now);
  return null;
}

const find = (raw: string) => codes[raw.replace(/[\s-]/g, '').toUpperCase()];

function redeem(raw: string): MockAnswer {
  const found = find(raw);
  if (!found) return error(404, 'invalid_code', 'no perk has this code');
  if (found.status === 'used') return error(409, 'already_used', `this code was already used at ${found.used_at}`, { used_at: found.used_at, used_by: found.used_by });
  if (found.status === 'demo') return error(409, 'demo_code', 'this is a DEMO perk: it is not given at the festival');
  Object.assign(found, { status: 'used', used_at: new Date().toISOString(), used_by: { display_name: 'Ana' } });
  return { body: found };
}

export const redeemMocks: MockRoute[] = [
  { method: 'GET', path: '/api/staff/perks/:code', answer: ({ params }) => gate() ?? (find(params.code) ? { body: find(params.code) } : error(404, 'invalid_code', 'no perk has this code')) },
  { method: 'POST', path: '/api/staff/perks/:code/redeem', answer: ({ params }) => gate() ?? redeem(params.code) },
];
