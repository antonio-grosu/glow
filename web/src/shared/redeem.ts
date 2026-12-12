/**
 * "Validează perk" (BE-19, US-16): festival staff check a fan's perk code at the gate or the stand and redeem it once.
 * Codes are case-insensitive and ignore spaces and dashes; a DEMO perk's code is never given.
 */
import { ApiError, apiFetch, getJson } from './api';
import type { FestivalId } from './data';

export type CodeStatus = 'valid' | 'used' | 'demo';

export interface CodeCheck {
  code: string;
  perk: { perk_id: string; title: string; festival: FestivalId };
  status: CodeStatus;
  used_at: string | null;
  used_by: { display_name: string | null } | null;
}

export type Checked =
  | { kind: 'found'; check: CodeCheck }
  | { kind: 'invalid' }
  | { kind: 'too_many' };

const CODE = /^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]{8}$/;

/** A typed code as the server keeps it ("k7q2-9mzd" → "K7Q29MZD"), or null when it cannot be a perk code. */
export function normalizePerkCode(raw: string): string | null {
  const code = raw.replace(/[\s-]/g, '').toUpperCase();
  return CODE.test(code) ? code : null;
}

export const showPerkCode = (code: string) => `${code.slice(0, 4)}-${code.slice(4)}`;

function known(error: unknown): Checked | null {
  if (!(error instanceof ApiError)) return null;
  if (error.code === 'invalid_code') return { kind: 'invalid' };
  if (error.code === 'too_many_checks') return { kind: 'too_many' };
  return null;
}

/** GET the code's check; an unknown code and too many checks are answers, anything else an error. */
export async function checkCode(code: string): Promise<Checked> {
  try {
    return { kind: 'found', check: await getJson<CodeCheck>(`/api/staff/perks/${encodeURIComponent(code)}`) };
  } catch (error) {
    const answer = known(error);
    if (answer) return answer;
    throw error;
  }
}

/**
 * Redeem the code: the used check, or what stopped it. Another staff member who redeemed it a moment earlier
 * (409 already_used) turns it into "used", with their time and name.
 */
export async function redeemCode(code: string, before: CodeCheck): Promise<Checked> {
  try {
    const response = await apiFetch(`/api/staff/perks/${encodeURIComponent(code)}/redeem`, { method: 'POST' });
    return { kind: 'found', check: await response.json() };
  } catch (error) {
    if (error instanceof ApiError && error.code === 'already_used') {
      const usedBy = error.extra.used_by as CodeCheck['used_by'] | undefined;
      return { kind: 'found', check: { ...before, status: 'used', used_at: String(error.extra.used_at ?? ''), used_by: usedBy ?? null } };
    }
    if (error instanceof ApiError && error.code === 'demo_code') return { kind: 'found', check: { ...before, status: 'demo' } };
    const answer = known(error);
    if (answer) return answer;
    throw error;
  }
}

const TIME = new Intl.DateTimeFormat('ro-RO', { timeZone: 'Europe/Bucharest', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

/** The line under a checked code, in the words of US-16. */
export function statusLine(check: CodeCheck): string {
  if (check.status === 'valid') return 'Cod valid · se poate folosi o singură dată';
  if (check.status === 'demo') return 'Cod DEMO · nu se acordă';
  const when = check.used_at ? TIME.format(new Date(check.used_at)) : '';
  const who = check.used_by?.display_name ? ` de ${check.used_by.display_name}` : '';
  return `Folosit deja la ${when}${who}`;
}
