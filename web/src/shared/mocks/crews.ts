/**
 * BE-10 before it exists: crews kept in memory until the page reloads. The signed-in mock fan owns "Gașca de la gard"
 * (code K7Q2-9MZD); "Rândul 1" (MZD7-Q2K9) has room to join; "Plaja plină" (PXN8-W4RT) is full.
 */
import type { Crew, CrewMember } from '../crews';
import type { MockAnswer, MockRoute } from '.';

const LIMIT = 8;
const me = () => sessionStorage.getItem('glow.mockSession') ?? 'u_fan001';
const member = (user_id: string, display_name: string, is_owner = false): CrewMember => ({ user_id, display_name, is_owner, joined_at: '2027-07-10T20:00:00Z' });
const crew = (id: string, name: string, code: string, members: CrewMember[]): Crew => ({
  id, name, festival: 'beachplease', owner_id: members[0].user_id, invite_code: `${code.slice(0, 4)}-${code.slice(4)}`, invite_url: `/#/join/${code}`,
  members, member_limit: LIMIT, created_at: '2027-07-10T20:00:00Z',
});

const crews: Crew[] = [
  crew('g_gard01', 'Gașca de la gard', 'K7Q29MZD', [member('u_fan001', 'Andra Popescu', true), member('u_x7k2', 'Fan #x7k2'), member('u_m3p9', 'Mihai')]),
  crew('g_rand01', 'Rândul 1', 'MZD7Q2K9', [member('u_a1b2', 'Ioana', true), member('u_c3d4', 'Fan #c3d4')]),
  crew('g_plin01', 'Plaja plină', 'PXN8W4RT', Array.from({ length: LIMIT }, (_, i) => member(`u_full${i}`, `Fan #ful${i}`, i === 0))),
];

const error = (status: number, code: string, detail: string, extra: object = {}): MockAnswer => ({ status, body: { ...extra, detail, code } });
const byCode = (raw: string) => crews.find((c) => c.invite_url.endsWith(`/${raw.replace(/[\s-]/g, '').toUpperCase()}`));
const isMember = (c: Crew) => c.members.some((m) => m.user_id === me());
const mine = () => crews.filter(isMember);

function create(body: unknown): MockAnswer {
  const { name, festival } = (body ?? {}) as { name?: string; festival?: string };
  const trimmed = (name ?? '').trim();
  if (![...trimmed].length || [...trimmed].length > 40) return error(400, 'bad_name', 'the crew\'s name needs 1 to 40 characters');
  const code = Math.random().toString(36).slice(2, 10).toUpperCase().replace(/[01ILO]/g, 'K').padEnd(8, 'Q');
  const created = { ...crew(`g_${code.toLowerCase()}`, trimmed, code, [member(me(), 'Andra Popescu', true)]), festival: (festival ?? 'beachplease') as Crew['festival'] };
  crews.push(created);
  return { status: 201, body: created };
}

function join(body: unknown): MockAnswer {
  const found = byCode(String((body as { invite_code?: string } | null)?.invite_code ?? ''));
  if (!found) return error(404, 'bad_invite', 'this invite code is not valid');
  if (isMember(found)) return error(409, 'already_member', 'you are already in this crew', { group_id: found.id });
  if (found.members.length >= LIMIT) return error(409, 'group_full', `the crew is full (${LIMIT}/${LIMIT})`);
  found.members.push(member(me(), 'Andra Popescu'));
  return { body: found };
}

function leave(id: string): MockAnswer {
  const found = crews.find((c) => c.id === id && isMember(c));
  if (!found) return error(404, 'not_found', `you are not in a crew '${id}'`);
  found.members = found.members.filter((m) => m.user_id !== me());
  if (!found.members.length) crews.splice(crews.indexOf(found), 1);
  else if (!found.members.some((m) => m.is_owner)) found.members[0].is_owner = true;
  return { status: 204 };
}

export const crewsMocks: MockRoute[] = [
  { method: 'GET', path: '/api/groups', answer: () => ({ body: { groups: mine() } }) },
  { method: 'POST', path: '/api/groups', answer: ({ body }) => create(body) },
  { method: 'GET', path: '/api/groups/invite/:code', answer: ({ params }) => {
    const found = byCode(params.code);
    return found ? { body: { name: found.name, festival: found.festival, member_count: found.members.length, is_member: isMember(found) } } : error(404, 'bad_invite', 'this invite code is not valid');
  } },
  { method: 'POST', path: '/api/groups/join', answer: ({ body }) => join(body) },
  { method: 'GET', path: '/api/groups/:id', answer: ({ params }) => { const found = mine().find((c) => c.id === params.id); return found ? { body: found } : error(404, 'not_found', 'not a member'); } },
  { method: 'DELETE', path: '/api/groups/:id/members/me', answer: ({ params }) => leave(params.id) },
];
