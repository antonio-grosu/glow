/**
 * GLOW's terms (BE-20, US-17): every fan accepts the current version at sign-up, and again when it changes. They say
 * the festival may use any video GLOW makes, so there is no per-clip opt-in. Staff are never asked, as on the server.
 * The terms state lives with the user (`user.terms`); App.tsx shows the terms first whenever mustAcceptTerms says so.
 */
import { apiFetch, getJson } from './api';
import type { User } from './auth';
import { getState, setState } from './store';

export interface Terms { version: string; title: string; summary: string; text_md: string; draft: boolean }

export const loadTerms = () => getJson<Terms>('/api/terms');

/** A fan whose accepted version is not the current one sees the terms before anything else. */
export const mustAcceptTerms = (user: User | null): boolean => !!user?.terms && user.role === 'fan' && user.terms.accepted_version !== user.terms.current_version;

/** Accept `version` (409 not_current_version if it is no longer the current one), then the app opens again. */
export async function acceptTerms(version: string): Promise<void> {
  await apiFetch('/api/terms/accept', { method: 'POST', body: JSON.stringify({ version }), headers: { 'Content-Type': 'application/json' } });
  const { user } = getState();
  if (user) setState({ user: { ...user, terms: { current_version: version, accepted_version: version } } });
}

/** "2026-12-12" -> "12 decembrie 2026". */
export function versionLabel(version: string): string {
  const day = new Date(`${version}T12:00:00Z`);
  return Number.isNaN(day.getTime()) ? version : day.toLocaleDateString('ro-RO', { day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC' });
}
