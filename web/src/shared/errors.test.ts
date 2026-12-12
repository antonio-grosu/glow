import { describe, expect, it } from 'vitest';
import { ApiError } from './api';
import { errorCopy } from './errors';

const apiError = (code: string, extra: Record<string, unknown> = {}) => new ApiError(400, code, 'detail', extra);

describe('errorCopy', () => {
  it.each([
    ['invalid_email', {}, 'Adresa de email nu e validă.'],
    ['weak_password', { reason: 'too_short' }, 'Parola trebuie să aibă cel puțin 8 caractere.'],
    ['weak_password', { reason: 'too_long' }, 'Parola poate avea cel mult 128 de caractere.'],
    ['weak_password', { reason: 'too_common' }, 'Parola asta e printre cele mai folosite. Alege alta.'],
    ['weak_password', { reason: 'something_new' }, 'Parola nu e destul de sigură.'],
    ['email_taken', {}, 'Există deja un cont cu acest email.'],
    ['bad_credentials', {}, 'Email sau parolă greșită.'],
    ['forbidden', {}, 'Doar echipa festivalului are acces aici.'],
  ])('%s %o', (code, extra, copy) => expect(errorCopy(apiError(code, extra))).toBe(copy));

  it('falls back for an unknown code, no code, or another error', () => {
    const fallback = 'Ceva n-a mers. Încearcă din nou.';
    expect(errorCopy(apiError('brand_new_code'))).toBe(fallback);
    expect(errorCopy(new ApiError(502, null, 'bad gateway'))).toBe(fallback);
    expect(errorCopy(new TypeError('Failed to fetch'))).toBe(fallback);
  });
});
