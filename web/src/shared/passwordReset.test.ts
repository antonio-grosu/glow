import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiFetch, RETURN_ROUTE_KEY } from './api';
import { canOpen, homeAfterReset, redirectFor, restoreSession, screenFor, type User } from './auth';
import { errorCopy } from './errors';
import { authMocks, resetMockState } from './mocks/auth';
import { confirmReset, handEmailToSignIn, LINK_SENT, requestResetLink, takeEmailForSignIn } from './passwordReset';
import { isPublic, parse, PUBLIC_ROUTES } from './router';
import { getState, setState } from './store';

const fan: User = { id: 'u_1', role: 'fan', display_name: 'Andra Popescu', email_masked: 'a•••@gmail.com' };
const staff: User = { id: 'u_2', role: 'staff', display_name: null, email_masked: 'm•••@glow.ro' };
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const fetchMock = vi.fn<typeof fetch>();
const TOKEN = 'k3Jp9xQ2-rT_7vWb';
const everythingStored = () => [sessionStorage, localStorage].flatMap((s) => Array.from({ length: s.length }, (_, i) => `${s.key(i)}=${s.getItem(s.key(i)!)}`)).join(' ');

const mock = (path: string) => (body: unknown) => authMocks.find((r) => r.method === 'POST' && r.path === path)!.answer({ params: {}, query: new URLSearchParams(), body });
const askMock = mock('/api/auth/password-reset');
const confirmMock = mock('/api/auth/password-reset/confirm');
const loginMock = mock('/api/auth/login');

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock);
  sessionStorage.clear();
  localStorage.clear();
  location.hash = '#/login';
  resetMockState();
  setState({ user: null, authChecked: false, demo: false });
});
afterEach(() => { vi.resetAllMocks(); vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

describe('mocks from the BE-21 contract', () => {
  it('answer every well-formed request 202 {sent: true}', () => {
    const answers = ['fan@glow.ro', 'nobody@glow.ro', ' Staff@Glow.ro '].map((email) => askMock({ email }));
    for (const answer of answers) expect(answer).toEqual({ status: 202, body: { sent: true } });
  });

  it('refuse a malformed email', () => {
    expect(askMock({ email: 'ana@gmail' })).toMatchObject({ status: 400, body: { code: 'invalid_email' } });
  });

  it('refuse a weak password like the server (the link stays usable), then work once', () => {
    expect(confirmMock({ token: 'fan', password: 'scurta' })).toMatchObject({ status: 400, body: { code: 'weak_password', reason: 'too_short' } });
    expect(confirmMock({ token: 'fan', password: 'password' })).toMatchObject({ status: 400, body: { code: 'weak_password', reason: 'too_common' } });
    expect(confirmMock({ token: 'fan', password: 'x'.repeat(129) })).toMatchObject({ status: 400, body: { code: 'weak_password', reason: 'too_long' } });
    expect(confirmMock({ token: 'fan', password: 'plaja-la-mare-2027' })).toMatchObject({ status: 200, body: { user: { role: 'fan' } } });
    // the new password replaces the old one, and the link now answers like a used one
    expect(loginMock({ email: 'fan@glow.ro', password: 'plaja-la-mare-2027' })).toMatchObject({ status: 200 });
    expect(loginMock({ email: 'fan@glow.ro', password: 'festival2027' })).toMatchObject({ status: 401 });
    expect(confirmMock({ token: 'fan', password: 'alta-parola-buna' })).toMatchObject({ status: 410, body: { code: 'reset_link_expired' } });
  });

  it('answer 410 for the documented expired token and any unknown one', () => {
    for (const token of ['expired', 'nope', '']) {
      expect(confirmMock({ token, password: 'plaja-la-mare-2027' })).toMatchObject({ status: 410, body: { code: 'reset_link_expired' } });
    }
  });

  it('reset a staff account too', () => {
    expect(confirmMock({ token: 'staff', password: 'scena-mare-2027' })).toMatchObject({ status: 200, body: { user: { role: 'staff' } } });
  });
});

describe('requestResetLink', () => {
  it('asks the server for a link with the trimmed email', async () => {
    fetchMock.mockResolvedValue(json(202, { sent: true }));
    expect(await requestResetLink('  ana@gmail.com ')).toEqual({ kind: 'sent' });
    expect(fetchMock).toHaveBeenCalledWith('/api/auth/password-reset', expect.objectContaining({ method: 'POST', body: JSON.stringify({ email: 'ana@gmail.com' }) }));
  });

  it('ends on "sent" for any well-formed email: the client has no account-dependent branch', async () => {
    vi.stubEnv('VITE_API_MOCKS', '1');
    expect(await requestResetLink('fan@glow.ro')).toEqual({ kind: 'sent' });
    expect(await requestResetLink('nimeni@glow.ro')).toEqual({ kind: 'sent' });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(LINK_SENT).toBe('Dacă există un cont cu acest email, ți-am trimis un link.');
  });

  it('refuses a malformed email without calling the server', async () => {
    expect(await requestResetLink('ana@gmail')).toEqual({ kind: 'problem', text: 'Adresa de email nu e validă.' });
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("shows the server's invalid_email", async () => {
    fetchMock.mockResolvedValue(json(400, { detail: 'this is not an email address', code: 'invalid_email' }));
    expect(await requestResetLink('ana@gmail.com')).toEqual({ kind: 'problem', text: 'Adresa de email nu e validă.' });
  });

  it('says something went wrong when the server cannot be reached', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
    expect(await requestResetLink('ana@gmail.com')).toEqual({ kind: 'problem', text: 'Ceva n-a mers. Încearcă din nou.' });
  });
});

describe('confirmReset', () => {
  it('signs in with the new password', async () => {
    fetchMock.mockResolvedValue(json(200, { user: fan }));
    expect(await confirmReset(TOKEN, 'plaja-la-mare-2027')).toEqual({ kind: 'signed_in', user: fan });
    expect(fetchMock).toHaveBeenCalledWith('/api/auth/password-reset/confirm', expect.objectContaining({ method: 'POST', body: JSON.stringify({ token: TOKEN, password: 'plaja-la-mare-2027' }) }));
  });

  it.each([
    ['too_short', 'Parola trebuie să aibă cel puțin 8 caractere.'],
    ['too_long', 'Parola poate avea cel mult 128 de caractere.'],
    ['too_common', 'Parola asta e printre cele mai folosite. Alege alta.'],
  ])('keeps the form on a weak password (%s)', async (reason, text) => {
    fetchMock.mockResolvedValue(json(400, { detail: 'weak', code: 'weak_password', reason }));
    expect(await confirmReset(TOKEN, 'password')).toEqual({ kind: 'weak', text });
  });

  it('turns an expired, used or unknown link into one answer', async () => {
    fetchMock.mockResolvedValue(json(410, { detail: 'this link has expired or was already used: ask for a new one', code: 'reset_link_expired' }));
    expect(await confirmReset(TOKEN, 'plaja-la-mare-2027')).toEqual({ kind: 'expired' });
  });

  it('says something went wrong when the server cannot be reached', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
    expect(await confirmReset(TOKEN, 'plaja-la-mare-2027')).toEqual({ kind: 'problem', text: 'Ceva n-a mers. Încearcă din nou.' });
  });
});

describe('the reset route', () => {
  it('reads the token from #/reset/<token>', () => {
    expect(parse(`#/reset/${TOKEN}`)).toEqual({ name: 'reset', param: TOKEN });
    expect(parse('#/reset')).toEqual({ name: 'reset', param: undefined });
  });

  it('is one of the public routes', () => {
    expect(PUBLIC_ROUTES).toEqual(expect.arrayContaining(['login', 'reset']));
    expect(isPublic(parse(`#/reset/${TOKEN}`))).toBe(true);
    expect(isPublic(parse('#/clips'))).toBe(false);
  });

  it('stays put on a 401 and never stores the token', async () => {
    location.hash = `#/reset/${TOKEN}`;
    fetchMock.mockResolvedValue(json(401, { detail: 'sign in first', code: 'not_signed_in' }));
    await restoreSession();
    await expect(apiFetch('/api/clips')).rejects.toBeInstanceOf(ApiError);
    expect(getState()).toMatchObject({ user: null, authChecked: true });
    expect(location.hash).toBe(`#/reset/${TOKEN}`);
    expect(sessionStorage.getItem(RETURN_ROUTE_KEY)).toBeNull();
    expect(everythingStored()).not.toContain(TOKEN);
  });

  it('still sends other signed-out routes to sign in', async () => {
    location.hash = '#/upload';
    fetchMock.mockResolvedValue(json(401, { detail: 'sign in first', code: 'not_signed_in' }));
    await expect(apiFetch('/api/clips')).rejects.toBeInstanceOf(ApiError);
    expect(location.hash).toBe('#/login');
    expect(sessionStorage.getItem(RETURN_ROUTE_KEY)).toBe('#/upload');
  });

  it('stays open to a signed-in fan or staff member: the reset signs this browser in to the link’s account', () => {
    const route = parse(`#/reset/${TOKEN}`);
    expect(canOpen('fan', route)).toBe(true);
    expect(canOpen('staff', route)).toBe(true);
    expect(redirectFor(fan, route)).toBeNull();
    expect(redirectFor(staff, route)).toBeNull();
  });

  it('lands a fan on Clipurile mele and staff on their home, dropping a remembered route', () => {
    sessionStorage.setItem(RETURN_ROUTE_KEY, '#/upload');
    expect(homeAfterReset('fan')).toBe('/clips');
    expect(sessionStorage.getItem(RETURN_ROUTE_KEY)).toBeNull();
    sessionStorage.setItem(RETURN_ROUTE_KEY, '#/staff/events');
    expect(homeAfterReset('staff')).toBe('/staff/insights');
    expect(sessionStorage.getItem(RETURN_ROUTE_KEY)).toBeNull();
  });
});

describe('screenFor (the screen App shows)', () => {
  const at = (hash: string) => parse(hash);
  it('waits for the session first', () => {
    expect(screenFor(null, false, at(`#/reset/${TOKEN}`))).toBe('boot');
    expect(screenFor(fan, false, at('#/clips'))).toBe('boot');
  });

  it.each([[`#/reset/${TOKEN}`, 'reset'], ['#/reset', 'reset'], ['#/login', 'login'], ['#/clips', 'login'], ['#/staff/insights', 'login'], ['#/nope', 'login']])(
    'signed out, %s shows %s', (hash, shown) => expect(screenFor(null, true, at(hash))).toBe(shown));

  it.each([[`#/reset/${TOKEN}`, 'reset'], ['#/clips', 'clips'], ['#/login', 'boot'], ['#/staff/insights', 'boot']])(
    'a signed-in fan, %s shows %s', (hash, shown) => expect(screenFor(fan, true, at(hash))).toBe(shown));

  it.each([[`#/reset/${TOKEN}`, 'reset'], ['#/staff/insights', 'staff'], ['#/clips', 'boot'], ['#/login', 'boot']])(
    'staff, %s shows %s', (hash, shown) => expect(screenFor(staff, true, at(hash))).toBe(shown));

  it('still lands a signed-in user from sign-in on the remembered route, once', () => {
    sessionStorage.setItem(RETURN_ROUTE_KEY, '#/upload');
    expect(redirectFor(fan, at('#/login'))).toBe('/upload');
    expect(redirectFor(fan, at('#/login'))).toBe('/clips');
  });
});

describe('the email handed back to sign-in', () => {
  it('is handed once, trimmed, and kept in memory only', () => {
    handEmailToSignIn('  ana@gmail.com ');
    expect(everythingStored()).not.toContain('ana@gmail.com');
    expect(takeEmailForSignIn()).toBe('ana@gmail.com');
    expect(takeEmailForSignIn()).toBe('');
  });
});

describe('error copy', () => {
  it('names an expired link the way US-18 says', () => {
    expect(errorCopy(new ApiError(410, 'reset_link_expired', 'expired'))).toBe('Linkul a expirat · cere altul');
  });
});
