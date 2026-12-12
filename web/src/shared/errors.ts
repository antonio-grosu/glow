/** Romanian copy for every API error code (ApiError.code), in one place so every screen says the same thing. */
import { ApiError } from './api';

const COPY: Record<string, string> = {
  forbidden: 'Doar echipa festivalului are acces aici.',
};
const FALLBACK = 'Ceva n-a mers. Încearcă din nou.';

export function errorCopy(error: unknown): string {
  return (error instanceof ApiError && error.code && COPY[error.code]) || FALLBACK;
}
