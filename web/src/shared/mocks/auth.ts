/**
 * Accounts from the BE-02 contract, kept in memory. Two seeded accounts: fan@glow.ro / festival2027 (fan) and
 * staff@glow.ro / staff-glow-2027 (staff). The session lives in sessionStorage so a reload keeps it, like the cookie.
 * Every User carries its `terms` block, and sign-up needs the current `terms_version` (BE-20, mocks/terms.ts).
 */
import type { User } from '../auth';
import { mockBadges } from './perks';
import { mockTikTok } from './tiktok';
import type { MockAnswer, MockRoute } from '.';
import { acceptTermsFor, isCurrentTerms, termsMocks, termsOf } from './terms';

const SESSION_KEY = 'glow.mockSession';
const WINDOW_MS = 15 * 60 * 1000;
const MAX_FAILURES = 5;
const COMMON = ['password', '12345678', '123456789', 'parola123', 'qwertyui'];

interface Account { user: User; email: string; password: string }

const mask = (email: string) => `${email[0]}•••@${email.split('@')[1]}`;
const account = (id: string, email: string, password: string, role: User['role'], name: string | null): Account => ({ email, password, user: { id, role, display_name: name, email_masked: mask(email) } });

const accounts: Account[] = [account('u_fan001', 'fan@glow.ro', 'festival2027', 'fan', 'Andra Popescu'), account('u_staff01', 'staff@glow.ro', 'staff-glow-2027', 'staff', 'Ana')];
const failures = new Map<string, number[]>();

const error = (status: number, code: string, detail: string, extra: object = {}): MockAnswer => ({ status, body: { ...extra, detail, code } });
const withTerms = (user: User): User => ({ ...user, terms: termsOf(user.id) });
const signedIn = (user: User, status = 200): MockAnswer => { sessionStorage.setItem(SESSION_KEY, user.id); return { status, body: { user: withTerms(user) } }; };
const field = (body: unknown, name: string) => { const value = (body as Record<string, unknown> | null)?.[name]; return typeof value === 'string' ? value : ''; };
const emailOk = (email: string) => /^[^\s@]+@[^\s@.]+(\.[^\s@.]+)+$/.test(email);

function weakness(password: string): string | null {
  const length = [...password.normalize('NFKC')].length;
  if (length < 8) return 'too_short';
  if (length > 128) return 'too_long';
  return COMMON.includes(password.toLowerCase()) ? 'too_common' : null;
}

function signup(body: unknown): MockAnswer {
  const termsVersion = field(body, 'terms_version');
  if (!isCurrentTerms(termsVersion)) return error(409, 'not_current_version', 'accept the current terms to create an account');
  const email = field(body, 'email').trim().toLowerCase();
  const password = field(body, 'password');
  if (!emailOk(email)) return error(400, 'invalid_email', 'this is not an email address');
  const reason = weakness(password);
  if (reason) return error(400, 'weak_password', `weak password: ${reason}`, { reason });
  if (accounts.some((a) => a.email === email)) return error(409, 'email_taken', 'there is already an account with this email');
  const created = account(`u_${Math.random().toString(36).slice(2, 8)}`, email, password, 'fan', field(body, 'display_name').trim().slice(0, 40) || null);
  accounts.push(created);
  acceptTermsFor(created.user.id, termsVersion);
  return signedIn(created.user, 201);
}

function login(body: unknown): MockAnswer {
  const email = field(body, 'email').trim().toLowerCase();
  const now = Date.now();
  const recent = (failures.get(email) ?? []).filter((at) => now - at < WINDOW_MS);
  if (recent.length >= MAX_FAILURES) {
    const retryAfterS = Math.ceil((recent[0] + WINDOW_MS - now) / 1000);
    return error(429, 'too_many_attempts', 'too many failed attempts', { retry_after_s: retryAfterS });
  }
  const found = accounts.find((a) => a.email === email && a.password === field(body, 'password'));
  if (!found) {
    failures.set(email, [...recent, now]);
    return error(401, 'bad_credentials', 'wrong email or password');
  }
  failures.delete(email);
  return signedIn(found.user);
}

const sessionAccount = () => accounts.find((a) => a.user.id === sessionStorage.getItem(SESSION_KEY));

export const mockSessionRole = () => sessionAccount()?.user.role ?? null;

function me(): MockAnswer {
  const found = sessionAccount();
  return found ? { body: { user: withTerms(found.user), badges: mockBadges(), tiktok: mockTikTok() } } : error(401, 'not_signed_in', 'sign in first');
}

/**
 * Password reset (BE-21). Asking for a link always answers 202 {sent: true}, account or not; nothing is sent. Reset
 * links to open with VITE_API_MOCKS=1: #/reset/fan (fan@glow.ro) and #/reset/staff (staff@glow.ro) work once per page
 * load, then answer like a used link; #/reset/expired (or any other token) answers 410 reset_link_expired. A weak
 * password answers 400 weak_password before the link is checked, so the link stays usable, as on the server.
 */
const RESET_TOKENS: Record<string, string> = { fan: 'fan@glow.ro', staff: 'staff@glow.ro' };
const usedTokens = new Set<string>();
const SEEDED = accounts.map((a) => ({ ...a, user: { ...a.user } }));

/** Back to the seeded accounts, no failed sign-ins, no used links and no session: for tests' beforeEach. */
export function resetMockState() {
  accounts.splice(0, accounts.length, ...SEEDED.map((a) => ({ ...a, user: { ...a.user } })));
  failures.clear();
  usedTokens.clear();
  sessionStorage.removeItem(SESSION_KEY);
}

function requestReset(body: unknown): MockAnswer {
  return emailOk(field(body, 'email').trim().toLowerCase()) ? { status: 202, body: { sent: true } } : error(400, 'invalid_email', 'this is not an email address');
}

function confirmReset(body: unknown): MockAnswer {
  const password = field(body, 'password');
  const reason = weakness(password);
  if (reason) return error(400, 'weak_password', `weak password: ${reason}`, { reason });
  const token = field(body, 'token');
  const found = !usedTokens.has(token) && accounts.find((a) => a.email === RESET_TOKENS[token]);
  if (!found) return error(410, 'reset_link_expired', 'this link has expired or was already used: ask for a new one');
  usedTokens.add(token);
  found.password = password;
  return signedIn(found.user);
}

export const authMocks: MockRoute[] = [
  { method: 'POST', path: '/api/auth/signup', answer: ({ body }) => signup(body) },
  { method: 'POST', path: '/api/auth/login', answer: ({ body }) => login(body) },
  { method: 'GET', path: '/api/me', answer: () => me() },
  { method: 'POST', path: '/api/auth/logout', answer: () => { sessionStorage.removeItem(SESSION_KEY); return { status: 204 }; } },
  { method: 'POST', path: '/api/auth/password-reset', answer: ({ body }) => requestReset(body) },
  { method: 'POST', path: '/api/auth/password-reset/confirm', answer: ({ body }) => confirmReset(body) },
  ...termsMocks(() => sessionAccount()?.user.id ?? null),
];
