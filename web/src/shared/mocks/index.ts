/**
 * Fake API answers for VITE_API_MOCKS=1, written from the backend contracts so a screen can be built before its
 * endpoint exists. Each area adds its routes in mocks/<area>.ts; a request no route answers goes to the real backend.
 */
import { authMocks } from './auth';
import { choirMocks } from './choir';
import { clipsMocks } from './clips';
import { crewClipsMocks } from './crewClips';
import { crewsMocks } from './crews';
import { postsMocks } from './posts';
import { followedMocks } from './followed';
import { perksMocks } from './perks';
import { redeemMocks } from './redeem';
import { staffMocks } from './staff';
import { tiktokMocks } from './tiktok';
import { statsMocks } from './stats';
import { eventsMocks } from './events';
import { festivalsMocks } from './festivals';
import { insightsMocks } from './insights';
import { echoMocks } from './echo';
import { runsMocks } from './runs';

export interface MockRequest { params: Record<string, string>; query: URLSearchParams; body: unknown }
export interface MockAnswer { status?: number; body?: unknown }
export interface MockRoute { method: string; path: string; answer: (request: MockRequest) => MockAnswer | null }

const ROUTES: MockRoute[] = [...authMocks, ...insightsMocks, ...echoMocks, ...eventsMocks, ...festivalsMocks, ...clipsMocks, ...crewsMocks, ...postsMocks, ...statsMocks, ...perksMocks, ...staffMocks, ...tiktokMocks, ...redeemMocks, ...followedMocks, ...crewClipsMocks, ...runsMocks, ...choirMocks];
const LATENCY_MS = 300;

export function matchPath(pattern: string, path: string): Record<string, string> | null {
  const wanted = pattern.split('/');
  const given = path.split('/');
  if (wanted.length !== given.length) return null;
  const params: Record<string, string> = {};
  for (const [i, part] of wanted.entries()) {
    if (part.startsWith(':')) params[part.slice(1)] = decodeURIComponent(given[i]);
    else if (part !== given[i]) return null;
  }
  return params;
}

const readBody = (body: RequestInit['body']) => (typeof body === 'string' ? JSON.parse(body) : body ?? null);

export async function answerFromMocks(url: string, init: RequestInit, routes: MockRoute[] = ROUTES): Promise<Response | null> {
  const { pathname, searchParams } = new URL(url, location.origin);
  const method = (init.method ?? 'GET').toUpperCase();
  for (const route of routes) {
    const params = route.method === method ? matchPath(route.path, pathname) : null;
    if (!params) continue;
    const answer = route.answer({ params, query: searchParams, body: readBody(init.body) });
    if (!answer) continue;
    const { status = 200, body } = answer;
    await new Promise((resolve) => setTimeout(resolve, LATENCY_MS));
    return new Response(body === undefined ? null : JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  }
  return null;
}
