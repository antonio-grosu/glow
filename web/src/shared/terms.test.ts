import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiFetch } from './api';
import { restoreSession, screenFor, type User } from './auth';
import { errorCopy } from './errors';
import { authMocks, resetMockState } from './mocks/auth';
import { NEW_TERMS_KEY } from './mocks/terms';
import { parse } from './router';
import { getState, setState } from './store';
import { acceptTerms, mustAcceptTerms, versionLabel } from './terms';

const V1 = '2026-12-12';
const V2 = '2027-01-15';
const person = (role: User['role'], accepted: string | null, current = V1): User => ({ id: 'u_1', role, display_name: null, email_masked: 'a•••@gmail.com', terms: { current_version: current, accepted_version: accepted } });
const json = (status: number, body?: unknown) => new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock);
  sessionStorage.clear();
  localStorage.clear();
  location.hash = '#/clips';
  setState({ user: null, authChecked: true, demo: false });
});
afterEach(() => { vi.resetAllMocks(); vi.unstubAllGlobals(); });

describe('the terms guard', () => {
  it('lets in a fan who accepted the current version', () => expect(mustAcceptTerms(person('fan', V1))).toBe(false));
  it('shows the terms first to a fan who accepted an older version', () => expect(mustAcceptTerms(person('fan', V1, V2))).toBe(true));
  it('shows the terms first to a fan who never accepted any', () => expect(mustAcceptTerms(person('fan', null))).toBe(true));
  it('never asks staff, as the server does not', () => {
    expect(mustAcceptTerms(person('staff', null))).toBe(false);
    expect(mustAcceptTerms(person('staff', V1, V2))).toBe(false);
  });
  it('asks nobody without a terms block (demo mode) or signed out', () => {
    expect(mustAcceptTerms({ ...person('fan', null), terms: undefined })).toBe(false);
    expect(mustAcceptTerms(null)).toBe(false);
  });
});

describe('screenFor: the terms before anything else', () => {
  it('opens the route for a fan who accepted the current version', () => expect(screenFor(person('fan', V1), true, parse('#/upload'))).toBe('upload'));
  it('shows the terms, whatever the route, to a fan who did not', () => {
    for (const hash of ['#/upload', '#/clips', '#/studio/fan_01', '#/result/fan_01', '#/terms', '#/login', '#/staff/insights']) {
      expect(screenFor(person('fan', V1, V2), true, parse(hash))).toBe('terms');
    }
  });
  it('never stops staff', () => expect(screenFor(person('staff', null, V2), true, parse('#/staff/insights'))).toBe('staff'));
  it('lets a reset link through, since the reset signs this browser in to the link’s own account', () => {
    expect(screenFor(person('fan', V1, V2), true, parse('#/reset/tok'))).toBe('reset');
    expect(screenFor(person('fan', null), true, parse('#/reset'))).toBe('reset');
  });
  it('opens #/terms to everyone, signed in or out', () => {
    expect(screenFor(null, true, parse('#/terms'))).toBe('terms');
    expect(screenFor(person('fan', V1), true, parse('#/terms'))).toBe('terms');
    expect(screenFor(person('staff', null), true, parse('#/terms'))).toBe('terms');
  });
});

describe('a new version', () => {
  it('asks again at the next session restore, and not after it is accepted', async () => {
    setState({ user: person('fan', V1) });
    expect(mustAcceptTerms(getState().user)).toBe(false);

    fetchMock.mockResolvedValueOnce(json(200, { user: person('fan', V1, V2) }));
    await restoreSession();
    expect(mustAcceptTerms(getState().user)).toBe(true);

    fetchMock.mockResolvedValueOnce(json(204));
    await acceptTerms(V2);
    expect(fetchMock).toHaveBeenLastCalledWith('/api/terms/accept', expect.objectContaining({ method: 'POST', body: JSON.stringify({ version: V2 }) }));
    expect(getState().user?.terms).toEqual({ current_version: V2, accepted_version: V2 });
    expect(mustAcceptTerms(getState().user)).toBe(false);
  });

  it('keeps asking when the version changed again meanwhile (409)', async () => {
    setState({ user: person('fan', V1, V2) });
    fetchMock.mockResolvedValueOnce(json(409, { code: 'not_current_version', detail: 'not current' }));
    await expect(acceptTerms(V2)).rejects.toMatchObject({ status: 409, code: 'not_current_version' });
    expect(mustAcceptTerms(getState().user)).toBe(true);
  });
});

describe('403 terms_not_accepted from an upload', () => {
  it('reads the user again, so the terms open first', async () => {
    setState({ user: person('fan', V1) });
    fetchMock.mockResolvedValueOnce(json(403, { code: 'terms_not_accepted', detail: 'accept the current terms before uploading' }));
    fetchMock.mockResolvedValueOnce(json(200, { user: person('fan', V1, V2) }));
    const error = await apiFetch('/api/runs?name=fan_01.mp4', { method: 'POST' }).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(errorCopy(error)).toBe('Acceptă termenii GLOW ca să poți încărca clipuri.');
    await vi.waitFor(() => expect(mustAcceptTerms(getState().user)).toBe(true));
    expect(fetchMock).toHaveBeenLastCalledWith('/api/me', { credentials: 'same-origin' });
    expect(location.hash).toBe('#/clips');
  });

  it('does not read the user again for other refusals', async () => {
    setState({ user: person('fan', V1) });
    fetchMock.mockResolvedValueOnce(json(403, { code: 'forbidden', detail: 'staff only' }));
    await expect(apiFetch('/api/staff/events')).rejects.toMatchObject({ status: 403 });
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });
});

describe('error copy', () => {
  it.each([
    ['not_current_version', 409, 'Termenii s-au schimbat între timp. Citește versiunea nouă și acceptă-o.'],
    ['terms_not_accepted', 403, 'Acceptă termenii GLOW ca să poți încărca clipuri.'],
    ['not_signed_in', 401, 'Sesiunea ta s-a încheiat. Intră din nou în cont.'],
  ])('%s', (code, status, copy) => expect(errorCopy(new ApiError(status, code, 'x'))).toBe(copy));
});

describe('versionLabel', () => {
  it('names the day in Romanian', () => expect(versionLabel(V1)).toBe('12 decembrie 2026'));
  it('keeps a version that is not a day', () => expect(versionLabel('v2')).toBe('v2'));
});

describe('the BE-20 mocks', () => {
  /** These routes always answer (null would mean "not mine, try the next route"). */
  const call = (method: string, path: string, body: unknown = null) => authMocks.find((r) => r.method === method && r.path === path)!.answer({ params: {}, query: new URLSearchParams(), body })!;
  const signup = (email: string, terms_version?: string) => call('POST', '/api/auth/signup', { email, password: 'plaja-la-mare-2027', terms_version });

  it('refuses a sign-up without the current version, and creates nothing', () => {
    expect(signup('fara-termeni@glow.ro')).toMatchObject({ status: 409, body: { code: 'not_current_version' } });
    expect(signup('vechi@glow.ro', '2026-01-01')).toMatchObject({ status: 409, body: { code: 'not_current_version' } });
    expect(call('POST', '/api/auth/login', { email: 'fara-termeni@glow.ro', password: 'plaja-la-mare-2027' })).toMatchObject({ status: 401 });
  });

  it('records the version accepted at sign-up', () => {
    const answer = signup('nou@glow.ro', V1) as { status: number; body: { user: User } };
    expect(answer.status).toBe(201);
    expect(answer.body.user.terms).toEqual({ current_version: V1, accepted_version: V1 });
  });

  it('serves a draft text and simulates a new version with the localStorage switch', () => {
    expect(call('GET', '/api/terms').body).toMatchObject({ version: V1, draft: true, summary: expect.stringContaining('Orice clip făcut de GLOW') });
    call('POST', '/api/auth/login', { email: 'fan@glow.ro', password: 'festival2027' });
    expect((call('GET', '/api/me').body as { user: User }).user.terms).toEqual({ current_version: V1, accepted_version: V1 });

    localStorage.setItem(NEW_TERMS_KEY, '1');
    expect(call('GET', '/api/terms').body).toMatchObject({ version: V2, draft: true });
    const user = (call('GET', '/api/me').body as { user: User }).user;
    expect(user.terms).toEqual({ current_version: V2, accepted_version: V1 });
    expect(mustAcceptTerms(user)).toBe(true);

    expect(call('POST', '/api/terms/accept', { version: V1 })).toMatchObject({ status: 409, body: { code: 'not_current_version' } });
    expect(call('POST', '/api/terms/accept', { version: V2 })).toEqual({ status: 204 });
    expect((call('GET', '/api/me').body as { user: User }).user.terms).toEqual({ current_version: V2, accepted_version: V2 });

    localStorage.removeItem(NEW_TERMS_KEY);   // a version that is gone no longer counts, as on the server
    expect((call('GET', '/api/me').body as { user: User }).user.terms).toEqual({ current_version: V1, accepted_version: V1 });
  });

  it('asks staff nothing and answers 401 to an accept while signed out', () => {
    call('POST', '/api/auth/login', { email: 'staff@glow.ro', password: 'staff-glow-2027' });
    expect(mustAcceptTerms((call('GET', '/api/me').body as { user: User }).user)).toBe(false);
    sessionStorage.removeItem('glow.mockSession');
    expect(call('POST', '/api/terms/accept', { version: V1 })).toMatchObject({ status: 401, body: { code: 'not_signed_in' } });
  });

  it('answers 400 invalid_request to an accept without a JSON body, like the server; other JSON gets 409', () => {
    call('POST', '/api/auth/login', { email: 'fan@glow.ro', password: 'festival2027' });
    expect(call('POST', '/api/terms/accept', null)).toMatchObject({ status: 400, body: { code: 'invalid_request' } });
    expect(call('POST', '/api/terms/accept', new FormData())).toMatchObject({ status: 400, body: { code: 'invalid_request' } });
    expect(call('POST', '/api/terms/accept', [V1])).toMatchObject({ status: 409, body: { code: 'not_current_version' } });
    expect(call('POST', '/api/terms/accept', 'x')).toMatchObject({ status: 409, body: { code: 'not_current_version' } });
  });

  it('returns the user’s terms block after a reset, so the gate applies again', () => {
    resetMockState();
    localStorage.setItem(NEW_TERMS_KEY, '1');
    const answer = call('POST', '/api/auth/password-reset/confirm', { token: 'fan', password: 'alta-parola-buna-2027' }) as { status: number; body: { user: User } };
    expect(answer.status).toBe(200);
    expect(answer.body.user.terms).toEqual({ current_version: V2, accepted_version: V1 });
    expect(screenFor(answer.body.user, true, parse('#/clips'))).toBe('terms');
    resetMockState();
  });
});
