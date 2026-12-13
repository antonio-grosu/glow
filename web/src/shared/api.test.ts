import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError, apiFetch, getJson } from './api';
import { answerFromMocks } from './mocks';
import { redirectFor } from './auth';
import { parse } from './router';
import { getState, setState } from './store';

vi.mock('./mocks', () => ({ answerFromMocks: vi.fn() }));

const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const fetchMock = vi.fn<typeof fetch>();

beforeEach(() => {
  vi.stubGlobal('fetch', fetchMock);
  sessionStorage.clear();
  location.hash = '#/clips';
  setState({ user: { id: 'u_1', role: 'fan', display_name: null, email_masked: 'a•••@gmail.com' } });
});

afterEach(() => {
  vi.resetAllMocks();
  vi.unstubAllGlobals();
  vi.unstubAllEnvs();
});

describe('apiFetch', () => {
  it('sends same-origin cookies', async () => {
    fetchMock.mockResolvedValue(json(200, { ok: true }));
    await apiFetch('/api/me');
    expect(fetchMock).toHaveBeenCalledWith('/api/me', { credentials: 'same-origin' });
  });

  it('turns {detail, code} into an ApiError', async () => {
    fetchMock.mockResolvedValue(json(409, { detail: 'already linked', code: 'already_linked' }));
    const error = await apiFetch('/api/clips/1/post').catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 409, code: 'already_linked', message: 'already linked' });
  });

  it('keeps detail without a code, as the runs endpoints send it today', async () => {
    fetchMock.mockResolvedValue(json(404, { detail: "no run 'x'" }));
    await expect(apiFetch('/api/runs/x')).rejects.toMatchObject({ status: 404, code: null, message: "no run 'x'" });
  });

  it('keeps the extra fields of the error body', async () => {
    fetchMock.mockResolvedValue(json(429, { detail: 'too many', code: 'too_many_attempts', retry_after_s: 840 }));
    await expect(apiFetch('/api/auth/login')).rejects.toMatchObject({ code: 'too_many_attempts', extra: { retry_after_s: 840 } });
  });

  it('names the url and status when the body is not JSON', async () => {
    fetchMock.mockResolvedValue(new Response('Bad Gateway', { status: 502 }));
    await expect(apiFetch('/api/clips')).rejects.toMatchObject({ status: 502, code: null, message: '/api/clips: HTTP 502' });
  });

  it('on 401 remembers the route and sends the user to sign in', async () => {
    location.hash = '#/result/fan_01';
    fetchMock.mockResolvedValue(json(401, { detail: 'signed out', code: 'not_signed_in' }));
    await expect(apiFetch('/api/clips')).rejects.toMatchObject({ status: 401 });
    expect(sessionStorage.getItem('glow.returnTo')).toBe('#/result/fan_01');
    expect(getState().user).toBeNull();
    expect(location.hash).toBe('#/login');
  });

  const fanUpload = () => ({ clipId: 'local-1', file: new File(['a'], 'a.mp4'), festival: 'beachplease' as const, recordedAt: null, run: null });
  const signedOut401 = async () => {
    location.hash = '#/studio/local-1';
    fetchMock.mockResolvedValue(json(401, { detail: 'signed out', code: 'not_signed_in' }));
    await expect(apiFetch('/api/runs/r_1')).rejects.toMatchObject({ status: 401 });
  };

  it('on 401 the same fan, signed back in, still reaches their upload', async () => {
    const fan = getState().user!;
    setState({ upload: fanUpload() });
    await signedOut401();
    expect(sessionStorage.getItem('glow.returnTo')).toBe('#/studio/local-1');
    setState({ user: fan });
    expect(getState().upload?.clipId).toBe('local-1');
  });

  it('on 401 another account that signs in never gets the upload', async () => {
    setState({ upload: fanUpload() });
    await signedOut401();
    setState({ user: { id: 'u_9', role: 'fan', display_name: null, email_masked: 'b•••@gmail.com' } });
    expect(getState().upload).toBeNull();
  });

  it("after a 401 only the fan who left a route returns to it; another account lands on its home", async () => {
    const fan = getState().user!;
    location.hash = '#/result/IMG_1234_20261213-0101';   // a run id carries the fan's file name
    fetchMock.mockResolvedValue(json(401, { detail: 'signed out', code: 'not_signed_in' }));
    await expect(apiFetch('/api/clips')).rejects.toMatchObject({ status: 401 });
    expect(redirectFor({ ...fan, id: 'u_9' }, parse('#/login'))).toBe('/clips');
    expect(redirectFor(fan, parse('#/login'))).toBe('/clips');   // used up: nobody gets it afterwards

    setState({ user: fan });
    location.hash = '#/result/IMG_1234_20261213-0101';
    await expect(apiFetch('/api/clips')).rejects.toMatchObject({ status: 401 });
    expect(redirectFor(fan, parse('#/login'))).toBe('/result/IMG_1234_20261213-0101');
  });

  it('on 401 during sign-in stays on the login screen and keeps the remembered route', async () => {
    sessionStorage.setItem('glow.returnTo', '#/upload');
    location.hash = '#/login';
    fetchMock.mockResolvedValue(json(401, { detail: 'wrong code', code: 'wrong_code' }));
    await expect(apiFetch('/api/auth/verify', { method: 'POST' })).rejects.toMatchObject({ code: 'wrong_code' });
    expect(sessionStorage.getItem('glow.returnTo')).toBe('#/upload');
    expect(location.hash).toBe('#/login');
  });

  it('does not ask the mocks when VITE_API_MOCKS is off', async () => {
    fetchMock.mockResolvedValue(json(200, []));
    await apiFetch('/api/clips');
    expect(answerFromMocks).not.toHaveBeenCalled();
  });

  it('answers from the mocks when VITE_API_MOCKS=1', async () => {
    vi.stubEnv('VITE_API_MOCKS', '1');
    vi.mocked(answerFromMocks).mockResolvedValue(json(200, [{ id: 'c1' }]));
    expect(await getJson('/api/clips')).toEqual([{ id: 'c1' }]);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it('goes to the backend when no mock matches', async () => {
    vi.stubEnv('VITE_API_MOCKS', '1');
    vi.mocked(answerFromMocks).mockResolvedValue(null);
    fetchMock.mockResolvedValue(json(200, { id: 'run1' }));
    expect(await getJson('/api/runs/run1')).toEqual({ id: 'run1' });
  });

  it('treats a mocked error like a real one', async () => {
    vi.stubEnv('VITE_API_MOCKS', '1');
    vi.mocked(answerFromMocks).mockResolvedValue(json(400, { detail: 'not TikTok', code: 'not_a_tiktok_video' }));
    await expect(apiFetch('/api/clips/1/post', { method: 'POST' })).rejects.toMatchObject({ status: 400, code: 'not_a_tiktok_video' });
  });
});
