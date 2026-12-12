import { afterEach, describe, expect, it, vi } from 'vitest';
import { createCrew, inviteLink, joinCrew, leaveWarning, nameProblem, normalizeCode, shareInvite, showCode, type CrewMember } from './crews';
import { answerFromMocks } from './mocks';
import { crewsMocks } from './mocks/crews';

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

const member = (user_id: string, is_owner = false): CrewMember => ({ user_id, display_name: user_id, is_owner, joined_at: '2027-07-10T20:00:00Z' });
const crew = { name: 'Gașca', invite_code: 'K7Q2-9MZD', invite_url: '/#/join/K7Q29MZD' };
const mocked = async (url: string, init: RequestInit = {}) => {
  const response = (await answerFromMocks(url, init, crewsMocks))!;
  return { status: response.status, body: response.status === 204 ? null : await response.json() };
};
const post = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body) });

describe('the name', () => {
  it.each([['G', null], ['  Gașca de la gard 🔥  ', null], ['x'.repeat(40), null]])('accepts %j', (name, problem) => expect(nameProblem(name)).toBe(problem));
  it.each(['', '   ', 'x'.repeat(41)])('refuses %j', (name) => expect(nameProblem(name)).toBe('Numele are între 1 și 40 de caractere.'));
  it('counts an emoji as one character, as the server does', () => expect(nameProblem('🔥'.repeat(40))).toBeNull());
});

describe('the invite code', () => {
  it.each([['k7q2-9mzd', 'K7Q29MZD'], [' K7Q2 9MZD ', 'K7Q29MZD'], ['K7Q29MZD', 'K7Q29MZD']])('reads %j', (raw, code) => expect(normalizeCode(raw)).toBe(code));
  it('shows a code the way the server does', () => expect(showCode('K7Q29MZD')).toBe('K7Q2-9MZD'));
  it.each(['K7Q2', 'K7Q29MZD9', 'K0Q29MZD', 'K7Q2IMZD', ''])('refuses %j (length or look-alike characters)', (raw) => expect(normalizeCode(raw)).toBeNull());
});

describe('sharing the invite', () => {
  it('builds the absolute invite link', () => expect(inviteLink(crew)).toBe(`${location.origin}/#/join/K7Q29MZD`));
  it('uses the share sheet when there is one', async () => {
    const share = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { share });
    expect(await shareInvite(crew)).toBe('shared');
    expect(share.mock.calls[0][0].url).toBe(`${location.origin}/#/join/K7Q29MZD`);
  });
  it('says nothing when the fan closes the share sheet', async () => {
    vi.stubGlobal('navigator', { share: vi.fn().mockRejectedValue(new DOMException('closed', 'AbortError')) });
    expect(await shareInvite(crew)).toBe('cancelled');
  });
  it('copies the link without a share sheet, and falls back to copying by hand', async () => {
    const writeText = vi.fn().mockResolvedValue(undefined);
    vi.stubGlobal('navigator', { clipboard: { writeText } });
    expect(await shareInvite(crew)).toBe('copied');
    expect(writeText).toHaveBeenCalledWith(`${location.origin}/#/join/K7Q29MZD`);
    vi.stubGlobal('navigator', { clipboard: { writeText: vi.fn().mockRejectedValue(new Error('denied')) } });
    expect(await shareInvite(crew)).toBe('manual');
  });
});

describe('leaving', () => {
  it('warns the owner that the crew passes on, and the last member that it is deleted', () => {
    expect(leaveWarning({ members: [member('me', true), member('ana')] }, 'me')).toContain('trece la membrul cel mai vechi');
    expect(leaveWarning({ members: [member('ana', true), member('me')] }, 'me')).not.toContain('proprietarul');
    expect(leaveWarning({ members: [member('me', true)] }, 'me')).toContain('se șterg');
  });
});

describe('the requests', () => {
  it('sends the trimmed name and the festival, and the code as typed', async () => {
    const fetchMock = vi.fn<typeof fetch>().mockImplementation(async () => new Response(JSON.stringify({ id: 'g_1' })));
    vi.stubGlobal('fetch', fetchMock);
    await createCrew('  Gașca  ', 'galaxia');
    await joinCrew('K7Q29MZD');
    expect(fetchMock.mock.calls.map(([url, init]) => [url, init?.body])).toEqual([
      ['/api/groups', JSON.stringify({ name: 'Gașca', festival: 'galaxia' })],
      ['/api/groups/join', JSON.stringify({ invite_code: 'K7Q29MZD' })],
    ]);
  });
});

describe('the mocks follow the BE-10 contract', () => {
  it('previews, joins, refuses a second join and a full crew', async () => {
    expect(await mocked('/api/groups/invite/mzd7-q2k9')).toMatchObject({ status: 200, body: { name: 'Rândul 1', member_count: 2, is_member: false } });
    expect(await mocked('/api/groups/join', post({ invite_code: 'MZD7Q2K9' }))).toMatchObject({ status: 200, body: { id: 'g_rand01' } });
    expect(await mocked('/api/groups/join', post({ invite_code: 'MZD7Q2K9' }))).toMatchObject({ status: 409, body: { code: 'already_member', group_id: 'g_rand01' } });
    expect(await mocked('/api/groups/join', post({ invite_code: 'PXN8W4RT' }))).toMatchObject({ status: 409, body: { code: 'group_full' } });
    expect(await mocked('/api/groups/invite/AAAAAAAA')).toMatchObject({ status: 404, body: { code: 'bad_invite' } });
  });
  it('refuses a bad name, and a crew the fan left is no longer theirs', async () => {
    expect(await mocked('/api/groups', post({ name: '   ', festival: 'beachplease' }))).toMatchObject({ status: 400, body: { code: 'bad_name' } });
    expect((await mocked('/api/groups/g_gard01/members/me', { method: 'DELETE' })).status).toBe(204);
    expect((await mocked('/api/groups')).body.groups.map((g: { id: string }) => g.id)).not.toContain('g_gard01');
  });
});
