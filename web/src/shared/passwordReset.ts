/**
 * Password reset (BE-21, US-18): ask for a link by email, then set a new password with the link's token.
 *
 * Asking always ends on the same confirmation, whether or not the email has an account, so the form never tells who
 * has one. The token lives only in the link (#/reset/<token>) and in the one request that uses it: never in storage
 * or in a log. A new password signs the fan in (the server sets the session cookie).
 */
import { ApiError, apiFetch } from './api';
import { looksLikeEmail, type User } from './auth';
import { codeCopy, errorCopy } from './errors';

/** US-18 AC1: the one answer to every request, account or not. */
export const LINK_SENT = 'Dacă există un cont cu acest email, ți-am trimis un link.';

export type RequestOutcome = { kind: 'sent' } | { kind: 'problem'; text: string };
export type ResetOutcome = { kind: 'signed_in'; user: User } | { kind: 'weak'; text: string } | { kind: 'expired' } | { kind: 'problem'; text: string };

let emailForSignIn = '';
/** The email typed on the reset screen, handed to the sign-in form when the fan goes back: in memory only, never stored. */
export const handEmailToSignIn = (email: string) => { emailForSignIn = email.trim(); };
/** The handed-over email, once: the next call returns ''. */
export function takeEmailForSignIn(): string {
  const email = emailForSignIn;
  emailForSignIn = '';
  return email;
}

const postJson = (body: unknown): RequestInit => ({ method: 'POST', body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } });

/** Ask for a reset link. A malformed email is refused here with the server's own copy (invalid_email). */
export async function requestResetLink(email: string): Promise<RequestOutcome> {
  if (!looksLikeEmail(email)) return { kind: 'problem', text: codeCopy('invalid_email')! };
  try {
    await apiFetch('/api/auth/password-reset', postJson({ email: email.trim() }));
    return { kind: 'sent' };
  } catch (error) {
    return { kind: 'problem', text: errorCopy(error) };
  }
}

/** Set a new password with the link's token. A weak password keeps the link usable; an unknown, expired or used link
 * is one answer: expired. */
export async function confirmReset(token: string, password: string): Promise<ResetOutcome> {
  try {
    const { user } = await (await apiFetch('/api/auth/password-reset/confirm', postJson({ token, password }))).json();
    return { kind: 'signed_in', user };
  } catch (error) {
    if (error instanceof ApiError && error.code === 'reset_link_expired') return { kind: 'expired' };
    if (error instanceof ApiError && error.code === 'weak_password') return { kind: 'weak', text: errorCopy(error) };
    return { kind: 'problem', text: errorCopy(error) };
  }
}
