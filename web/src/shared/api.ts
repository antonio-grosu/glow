/**
 * The one way the app calls GLOW's API: same-origin cookies, `{detail, code}` errors become an ApiError, and a 401
 * remembers the route and sends the user to sign in. With VITE_API_MOCKS=1 the mocks answer first (shared/mocks).
 */
import { answerFromMocks } from './mocks';
import { go, parse } from './router';
import { setState } from './store';

const RETURN_ROUTE_KEY = 'glow.returnTo';

export class ApiError extends Error {
  constructor(readonly status: number, readonly code: string | null, message: string) {
    super(message);
    this.name = 'ApiError';
  }
}

export async function failure(response: Response, url: string): Promise<ApiError> {
  const body = await response.json().catch(() => null);
  const code = typeof body?.code === 'string' ? body.code : null;
  const message = typeof body?.detail === 'string' ? body.detail : `${url}: HTTP ${response.status}`;
  return new ApiError(response.status, code, message);
}

function sendToSignIn() {
  if (parse(location.hash).name === 'login') return;
  sessionStorage.setItem(RETURN_ROUTE_KEY, location.hash);
  setState({ signedIn: false });
  go('/login');
}

export const mocksOn = () => import.meta.env.VITE_API_MOCKS === '1';

export async function checked(response: Response, url: string): Promise<Response> {
  if (response.status === 401) sendToSignIn();
  if (!response.ok) throw await failure(response, url);
  return response;
}

export async function apiFetch(url: string, init: RequestInit = {}): Promise<Response> {
  const mocked = mocksOn() ? await answerFromMocks(url, init) : null;
  return checked(mocked ?? await fetch(url, { ...init, credentials: 'same-origin' }), url);
}

export async function getJson<T>(url: string): Promise<T> {
  return (await apiFetch(url)).json();
}
