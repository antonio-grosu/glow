/** Romanian copy for every API error code (ApiError.code), in one place so every screen says the same thing. */
import { ApiError } from './api';

const COPY: Record<string, string> = {
  forbidden: 'Doar echipa festivalului are acces aici.',
  bad_event: 'Verifică datele evenimentului.',
  unknown_festival: 'Festivalul ăsta nu există.',
  event_overlap: 'Pe scena asta există deja un eveniment care se suprapune cu acest interval.',
  bad_type: 'Tipul fișierului nu e acceptat.',
  needs_audio: 'Fișierul nu are sunet. GLOW sincronizează clipurile după sunet.',
  too_large: 'Fișierul e prea mare.',
};
const FALLBACK = 'Ceva n-a mers. Încearcă din nou.';

export const codeCopy = (code: string | null): string | null => (code && COPY[code]) || null;

export function errorCopy(error: unknown): string {
  return (error instanceof ApiError && codeCopy(error.code)) || FALLBACK;
}
