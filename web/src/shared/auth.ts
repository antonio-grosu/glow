/**
 * Accounts (BE-02): sign up, sign in, the session restored on load, sign out, and where each role may go. When the
 * backend cannot be reached, sign-in is a local demo labelled "mod demo · simulat" and no real account is involved.
 */
import type { TikTokConnection } from './tiktok';
import type { Badge } from './perks';
import { ApiError, apiFetch, getJson, RETURN_ROUTE_KEY, RETURN_ROUTE_USER_KEY } from './api';
import { USER } from './data';
import { isPublic, parse, type Route } from './router';
import { setState, TAB_USER_KEY } from './store';
import { mustAcceptTerms } from './terms';

/** `terms` (BE-20): the current version and the newest one this user accepted. The demo user has none. */
export interface UserTerms { current_version: string; accepted_version: string | null }
export interface User { id: string; role: 'fan' | 'staff'; display_name: string | null; email_masked: string; badges?: Badge[]; terms?: UserTerms; tiktok?: TikTokConnection }

export const MIN_PASSWORD_CHARS = 8;
export const MAX_PASSWORD_CHARS = 128;
export const MAX_DISPLAY_NAME_CHARS = 40;

const DEMO_KEY = 'glow.demoSignedIn';
const DEMO_USER: User = { id: 'demo', role: 'fan', display_name: USER.name, email_masked: '' };
const FAN_HOME = '/clips';
const STAFF_HOME = '/staff/insights';
const STAFF_PAGES = ['insights', 'events', 'clips', 'redeem', 'choir'];
/** Public routes (router.ts PUBLIC_ROUTES) a signed-in user is sent away from, to their landing page: only sign-in.
 * A reset link stays usable while signed in, because a reset signs this browser in to the link's account. */
const SIGNED_OUT_ONLY: Route['name'][] = ['login'];

const postJson = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } });

export async function signIn(email: string, password: string): Promise<User> {
  return (await (await apiFetch('/api/auth/login', postJson({ email, password }))).json()).user;
}

/** A new fan account that accepts `termsVersion`, the current terms (409 not_current_version if they changed). */
export async function signUp(email: string, password: string, displayName: string, termsVersion: string): Promise<User> {
  const body = { email, password, display_name: displayName.trim() || null, terms_version: termsVersion };
  return (await (await apiFetch('/api/auth/signup', postJson(body))).json()).user;
}

export async function restoreSession(): Promise<void> {
  try {
    const { user, badges, tiktok } = await getJson<{ user: User; badges?: Badge[]; tiktok?: TikTokConnection }>('/api/me');
    setState({ user: { ...user, ...(badges && { badges }), ...(tiktok && { tiktok }) }, authChecked: true, demo: false });
  } catch (error) {
    if (error instanceof ApiError && error.status === 401) return setState({ user: null, authChecked: true, demo: false });
    setState({ user: sessionStorage.getItem(DEMO_KEY) === '1' ? DEMO_USER : null, authChecked: true, demo: true });
  }
}

export function enterDemo() {
  sessionStorage.setItem(DEMO_KEY, '1');
  setState({ user: DEMO_USER });
}

export async function signOut(demo: boolean): Promise<void> {
  sessionStorage.removeItem(DEMO_KEY);
  sessionStorage.removeItem(TAB_USER_KEY);
  try {
    if (!demo) await apiFetch('/api/auth/logout', { method: 'POST' });
  } finally {
    setState({ user: null, upload: null });   // leaving on purpose: nothing of this fan stays in the tab
  }
}

export const passwordLength = (password: string) => [...password.normalize('NFKC')].length;

export const passwordRules = (password: string) => [
  { text: `cel puțin ${MIN_PASSWORD_CHARS} caractere`, ok: passwordLength(password) >= MIN_PASSWORD_CHARS },
  { text: `cel mult ${MAX_PASSWORD_CHARS} de caractere`, ok: passwordLength(password) <= MAX_PASSWORD_CHARS },
];

export function looksLikeEmail(raw: string): boolean {
  const email = raw.trim();
  const [local, domain, ...rest] = email.split('@');
  const labels = (domain ?? '').split('.');
  return !rest.length && !!local && labels.length >= 2 && labels.every(Boolean) && !/\s/.test(email) && email.length <= 254;
}

export function initialsOf(user: User): string {
  const words = (user.display_name ?? '').trim().split(/\s+/).filter(Boolean);
  const initials = words.length ? words.slice(0, 2).map((w) => [...w][0]).join('') : [...user.email_masked][0] ?? '?';
  return initials.toUpperCase();
}

export function canOpen(role: User['role'], route: Route): boolean {
  if (isPublic(route)) return !SIGNED_OUT_ONLY.includes(route.name);
  return role === 'staff' ? (route.name === 'staff' && STAFF_PAGES.includes(route.param ?? '') || (route.name === 'studio' || route.name === 'result') && !!route.choir) : route.name !== 'staff' && !route.choir;
}

/** The screen App shows: 'boot' until the session is known; for a signed-out visitor the route if it is public, else
 * sign-in; for a fan who has not accepted the current terms, the terms before anything else (US-17), except a reset
 * link: it signs this browser in to the link's account, whose own terms block then applies; for a signed-in user the
 * route if their role may open it, else 'boot' while redirectFor moves them on. */
export function screenFor(user: User | null, authChecked: boolean, route: Route): Route['name'] | 'boot' {
  if (!authChecked) return 'boot';
  if (!user) return isPublic(route) ? route.name : 'login';
  if (mustAcceptTerms(user) && route.name !== 'reset') return 'terms';
  return canOpen(user.role, route) ? route.name : 'boot';
}

const homeOf = (role: User['role']) => (role === 'staff' ? STAFF_HOME : FAN_HOME);

function forgetReturnRoute() {
  sessionStorage.removeItem(RETURN_ROUTE_KEY);
  sessionStorage.removeItem(RETURN_ROUTE_USER_KEY);
}

/** The remembered route, once: for the user who left it (or anyone, when nobody was signed in), if their role may open it. */
function takeLandingPath(user: User): string {
  const remembered = sessionStorage.getItem(RETURN_ROUTE_KEY);
  const leftBy = sessionStorage.getItem(RETURN_ROUTE_USER_KEY);
  forgetReturnRoute();
  const theirs = !leftBy || leftBy === user.id;
  return remembered && theirs && canOpen(user.role, parse(remembered)) ? remembered.replace(/^#/, '') : homeOf(user.role);
}

/** Where a reset lands: the role's home ("Clipurile mele" for a fan). A route remembered before the reset is dropped. */
export function homeAfterReset(role: User['role']): string {
  forgetReturnRoute();
  return homeOf(role);
}

export function redirectFor(user: User, route: Route): string | null {
  if (canOpen(user.role, route)) return null;
  return SIGNED_OUT_ONLY.includes(route.name) ? takeLandingPath(user) : homeOf(user.role);
}

export const minutesToWait = (retryAfterS: number) => Math.max(1, Math.ceil(retryAfterS / 60));
