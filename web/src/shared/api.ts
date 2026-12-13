/**
 * The one way the app calls GLOW's API: same-origin cookies, `{detail, code}` errors become an ApiError, and a 401
 * remembers the route and sends the user to sign in; a 403 terms_not_accepted shows the terms. With VITE_API_MOCKS=1
 * the mocks answer first (shared/mocks).
 */
import type { User } from './auth';
import { answerFromMocks } from './mocks';
import { go, isPublic, parse } from './router';
import { getState, setState, tabUserId } from './store';

export const RETURN_ROUTE_KEY = 'glow.returnTo';
/** Who was signed in when the route was remembered: only they return to it (a run id can carry their file name). */
export const RETURN_ROUTE_USER_KEY = 'glow.returnToUser';

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string | null, message: string, readonly extra: Record<string, unknown> = {}) {
    super(message);
    this.name = 'ApiError';
  }
}

export async function failure(response: Response, url: string): Promise<ApiError> {
  const body = await response.json().catch(() => null);
  const { detail, code, ...extra } = body && typeof body === 'object' && !Array.isArray(body) ? body : ({} as Record<string, unknown>);
  const message = typeof detail === 'string' ? detail : `${url}: HTTP ${response.status}`;
  return new ApiError(response.status, typeof code === 'string' ? code : null, message, extra);
}

/** A 401 on a signed-out route (sign-in, a reset link) stays there: that route is never remembered, so neither is a token. */
function sendToSignIn() {
  if (isPublic(parse(location.hash))) return;
  sessionStorage.setItem(RETURN_ROUTE_KEY, location.hash);
  const leaving = getState().user?.id ?? tabUserId();   // after a reload the store is empty, the tab still knows
  if (leaving) sessionStorage.setItem(RETURN_ROUTE_USER_KEY, leaving);
  else sessionStorage.removeItem(RETURN_ROUTE_USER_KEY);   // nobody signed in in this tab: the route is the link opened
  setState({ user: null });
  go('/login');
}

export const mocksOn = () => import.meta.env.VITE_API_MOCKS === '1';

/** 403 terms_not_accepted (an upload, BE-20): the terms changed since the user was read. The user read again says so,
 * and App shows the new terms before anything else (shared/terms.ts). */
function readTermsAgain() {
  void getJson<{ user: User }>('/api/me').then(({ user }) => setState({ user }), () => {});
}

export async function checked(response: Response, url: string): Promise<Response> {
  if (response.status === 401) sendToSignIn();
  if (response.ok) return response;
  const error = await failure(response, url);
  if (error.code === 'terms_not_accepted') readTermsAgain();
  throw error;
}

export async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const mocked = mocksOn() ? await answerFromMocks(url, init) : null;
  return checked(mocked ?? await fetch(url, { ...init, credentials: 'same-origin' }), url);
}

export async function getJson<T>(url: string): Promise<T> {
  return (await apiFetch(url)).json();
}
