import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RETURN_ROUTE_KEY } from './api';
import { canOpen, enterDemo, initialsOf, looksLikeEmail, minutesToWait, passwordRules, redirectFor, restoreSession, signOut, type User } from './auth';
import type { ClipUpload } from './backend';
import { parse } from './router';
import { getState, setState } from './store';

const fan: User = { id: 'u_1', role: 'fan', display_name: 'Andra Popescu', email_masked: 'a•••@gmail.com' };
const staff: User = { id: 'u_2', role: 'staff', display_name: null, email_masked: 'm•••@glow.ro' };
const fanUpload = (): ClipUpload => ({ clipId: 'local-1', file: new File(['a'], 'fan-a.mp4', { type: 'video/mp4' }), festival: 'beachplease', recordedAt: null, run: null });
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock);
  sessionStorage.clear();
  location.hash = '#/login';
  setState({ user: null, authChecked: false, demo: false });
});
afterEach(() => { vi.resetAllMocks(); vi.unstubAllGlobals(); });

describe('passwordRules', () => {
  const okFlags = (password: string) => passwordRules(password).map((r) => r.ok);
  it('needs 8 to 128 characters', () => {
    expect(okFlags('1234567')).toEqual([false, true]);
    expect(okFlags('12345678')).toEqual([true, true]);
    expect(okFlags('x'.repeat(129))).toEqual([true, false]);
  });
  it('counts characters, not UTF-16 units, after NFKC like the server', () => {
    expect(okFlags('🎉🎉🎉🎉🎉🎉🎉')).toEqual([false, true]);
    expect(okFlags('ﬁﬁﬁﬁ')).toEqual([true, true]);
  });
  it('keeps spaces', () => expect(okFlags('   a    ')).toEqual([true, true]));
});

describe('looksLikeEmail', () => {
  it.each(['ana@gmail.com', ' Ana@Gmail.com ', 'a.b+c@sub.domain.ro'])('accepts %s', (email) => expect(looksLikeEmail(email)).toBe(true));
  it.each(['', 'ana', 'ana@gmail', 'ana@.ro', 'ana@gmail.', 'ana@gmail..ro', 'a b@gmail.com', 'a@b@gmail.com', '@gmail.com'])('refuses "%s"', (email) => expect(looksLikeEmail(email)).toBe(false));
});

describe('initialsOf', () => {
  it('uses up to two words of the display name', () => expect(initialsOf(fan)).toBe('AP'));
  it('falls back to the masked email', () => expect(initialsOf(staff)).toBe('M'));
  it('handles a one-word name with diacritics', () => expect(initialsOf({ ...fan, display_name: 'ștefan' })).toBe('Ș'));
});

describe('role routing', () => {
  it.each([
    ['#/clips', true, false], ['#/upload', true, false], ['#/result/fan_01', true, false],
    ['#/staff/choir', false, true], ['#/studio/choir_1?choir=ev_1', false, true], ['#/result/choir_1?choir=ev_1', false, true],
    ['#/staff/insights', false, true], ['#/staff/events', false, true], ['#/staff', false, false], ['#/staff/nope', false, false], ['#/login', false, false],
  ])('%s: fan %s, staff %s', (hash, fanOk, staffOk) => {
    expect(canOpen('fan', parse(hash))).toBe(fanOk);
    expect(canOpen('staff', parse(hash))).toBe(staffOk);
  });

  it('sends fans away from staff screens and staff to their home', () => {
    expect(redirectFor(fan, parse('#/staff/insights'))).toBe('/clips');
    expect(redirectFor(staff, parse('#/clips'))).toBe('/staff/insights');
    expect(redirectFor(fan, parse('#/upload'))).toBeNull();
  });

  it('returns to the remembered route after sign-in, once', () => {
    sessionStorage.setItem(RETURN_ROUTE_KEY, '#/result/fan_01');
    expect(redirectFor(fan, parse('#/login'))).toBe('/result/fan_01');
    expect(redirectFor(fan, parse('#/login'))).toBe('/clips');
  });

  it('ignores a remembered route the role may not open', () => {
    sessionStorage.setItem(RETURN_ROUTE_KEY, '#/staff/events');
    expect(redirectFor(fan, parse('#/login'))).toBe('/clips');
    sessionStorage.setItem(RETURN_ROUTE_KEY, '#/upload');
    expect(redirectFor(staff, parse('#/login'))).toBe('/staff/insights');
  });
});

describe('restoreSession', () => {
  it('signs in the user of a live session', async () => {
    fetchMock.mockResolvedValue(json(200, { user: fan }));
    await restoreSession();
    expect(getState()).toMatchObject({ user: fan, authChecked: true, demo: false });
  });

  it('keeps the badges that /api/me sends next to the user (BE-09)', async () => {
    const badges = [{ perk_id: 'bp-badge', title: 'Creator Beach, Please! 2027' }];
    fetchMock.mockResolvedValue(json(200, { user: fan, badges }));
    await restoreSession();
    expect(getState().user).toEqual({ ...fan, badges });
  });

  it('leaves the user signed out on 401 and remembers the route', async () => {
    location.hash = '#/upload';
    fetchMock.mockResolvedValue(json(401, { detail: 'sign in first', code: 'not_signed_in' }));
    await restoreSession();
    expect(getState()).toMatchObject({ user: null, authChecked: true, demo: false });
    expect(sessionStorage.getItem(RETURN_ROUTE_KEY)).toBe('#/upload');
  });

  it('switches to the demo when the backend cannot be reached, and keeps a demo sign-in', async () => {
    fetchMock.mockRejectedValue(new TypeError('Failed to fetch'));
    await restoreSession();
    expect(getState()).toMatchObject({ user: null, authChecked: true, demo: true });
    enterDemo();
    await restoreSession();
    expect(getState().user).toMatchObject({ id: 'demo', role: 'fan' });
  });
});

describe('signOut', () => {
  it('revokes the session on the server', async () => {
    setState({ user: fan });
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await signOut(false);
    expect(fetchMock).toHaveBeenCalledWith('/api/auth/logout', expect.objectContaining({ method: 'POST' }));
    expect(getState().user).toBeNull();
  });

  it('ends a demo sign-in without calling the server', async () => {
    enterDemo();
    await signOut(true);
    expect(fetchMock).not.toHaveBeenCalled();
    expect(getState().user).toBeNull();
  });

  it("forgets the fan's upload, so the next fan cannot open their studio clip", async () => {
    setState({ user: fan, upload: fanUpload() });
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await signOut(false);
    expect(getState().upload).toBeNull();
  });

  it('forgets the upload even when the server cannot be reached', async () => {
    setState({ user: fan, upload: fanUpload() });
    fetchMock.mockRejectedValue(new TypeError('offline'));
    await expect(signOut(false)).rejects.toThrow();
    expect(getState()).toMatchObject({ user: null, upload: null });
  });
});

describe('per-fan state', () => {
  it('goes when another account signs in, without a sign-out in between', () => {
    setState({ user: fan, upload: fanUpload() });
    setState({ user: staff });
    expect(getState().upload).toBeNull();
  });

  it('stays while the same user is updated (badges, terms, TikTok)', () => {
    setState({ user: fan, upload: fanUpload() });
    setState({ user: { ...fan, badges: [] } });
    expect(getState().upload?.clipId).toBe('local-1');
  });

  it('an upload set together with the user is kept', () => {
    setState({ user: null });
    setState({ user: fan, upload: fanUpload() });
    expect(getState().upload?.clipId).toBe('local-1');
  });
});

describe('the return route after a reload', () => {
  const RUN = '#/result/IMG_1234_20261213-0101';   // a run id carries the fan's file name
  const reloadWithExpiredSession = async (hash: string) => {
    setState({ user: null });   // a reload: the store starts empty, sessionStorage stays
    location.hash = hash;
    fetchMock.mockResolvedValue(json(401, { detail: 'sign in first', code: 'not_signed_in' }));
    await restoreSession();
  };

  it("of A's tab sends another fan home, never to A's route", async () => {
    setState({ user: fan });
    await reloadWithExpiredSession(RUN);
    expect(redirectFor({ ...fan, id: 'u_9' }, parse('#/login'))).toBe('/clips');
  });

  it("of A's tab takes A back to their route", async () => {
    setState({ user: fan });
    await reloadWithExpiredSession(RUN);
    expect(redirectFor(fan, parse('#/login'))).toBe(RUN.slice(1));
  });

  it('of a fresh tab opened from an invite link lands whoever signs in on the invite', async () => {
    await reloadWithExpiredSession('#/join/ABCD2345');
    expect(redirectFor({ ...fan, id: 'u_9' }, parse('#/login'))).toBe('/join/ABCD2345');
  });

  it('after an explicit sign-out the tab no longer belongs to the fan who left', async () => {
    setState({ user: fan });
    fetchMock.mockResolvedValue(new Response(null, { status: 204 }));
    await signOut(false);
    await reloadWithExpiredSession('#/join/ABCD2345');
    expect(redirectFor({ ...fan, id: 'u_9' }, parse('#/login'))).toBe('/join/ABCD2345');
  });
});

describe('minutesToWait', () => {
  it.each([[840, 14], [61, 2], [60, 1], [5, 1], [0, 1]])('%s s → %s min', (seconds, minutes) => expect(minutesToWait(seconds)).toBe(minutes));
});
