import { afterEach, describe, expect, it, vi } from 'vitest';
import { checkCode, normalizePerkCode, redeemCode, showPerkCode, statusLine, type CodeCheck } from './redeem';

afterEach(() => { vi.unstubAllGlobals(); });

const check = (extra: Partial<CodeCheck> = {}): CodeCheck => ({
  code: 'K7Q29MZD', perk: { perk_id: 'bp-merch', title: 'Reducere de 20% la merch', festival: 'beachplease' }, status: 'valid', used_at: null, used_by: null, ...extra,
});
const answer = (status: number, body: unknown) => vi.stubGlobal('fetch', vi.fn<typeof fetch>().mockResolvedValue(new Response(JSON.stringify(body), { status })));

describe('the code as typed', () => {
  it.each([['k7q2-9mzd', 'K7Q29MZD'], [' K7Q2 9MZD ', 'K7Q29MZD'], ['K7Q29MZD', 'K7Q29MZD']])('reads %j', (raw, code) => expect(normalizePerkCode(raw)).toBe(code));
  it.each(['K7Q2', 'K7Q29MZD9', 'K0Q29MZD', 'K7Q2IMZD', 'K7Q2LMZD', ''])('refuses %j before asking the server', (raw) => expect(normalizePerkCode(raw)).toBeNull());
  it('shows it in two halves', () => expect(showPerkCode('K7Q29MZD')).toBe('K7Q2-9MZD'));
});

describe('the status line', () => {
  it('says valid, DEMO, or when and by whom it was used, in the festival\'s time', () => {
    expect(statusLine(check())).toBe('Cod valid · se poate folosi o singură dată');
    expect(statusLine(check({ status: 'demo' }))).toBe('Cod DEMO · nu se acordă');
    expect(statusLine(check({ status: 'used', used_at: '2027-07-10T19:05:00Z', used_by: { display_name: 'Mihai' } }))).toBe('Folosit deja la 10 iul., 22:05 de Mihai');
  });
});

describe('asking the server', () => {
  it('turns 404 invalid_code and 429 too_many_checks into answers', async () => {
    answer(404, { detail: 'no perk', code: 'invalid_code' });
    expect(await checkCode('K7Q29MZD')).toEqual({ kind: 'invalid' });
    answer(429, { detail: 'later', code: 'too_many_checks', retry_after_s: 60 });
    expect(await checkCode('K7Q29MZD')).toEqual({ kind: 'too_many' });
  });
  it('lets any other error through', async () => {
    answer(500, { detail: 'boom', code: 'internal_error' });
    await expect(checkCode('K7Q29MZD')).rejects.toMatchObject({ status: 500 });
  });
  it('shows a code another staff member redeemed a moment earlier as used, with their time and name', async () => {
    answer(409, { detail: 'used', code: 'already_used', used_at: '2027-07-10T19:05:00Z', used_by: { display_name: 'Ioana' } });
    expect(await redeemCode('K7Q29MZD', check())).toEqual({ kind: 'found', check: check({ status: 'used', used_at: '2027-07-10T19:05:00Z', used_by: { display_name: 'Ioana' } }) });
  });
  it('shows a DEMO code as DEMO when redeeming it is refused', async () => {
    answer(409, { detail: 'demo', code: 'demo_code' });
    expect(await redeemCode('K7Q29MZD', check())).toEqual({ kind: 'found', check: check({ status: 'demo' }) });
  });
});
