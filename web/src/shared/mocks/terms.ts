/**
 * The terms from the BE-20 contract (glow/terms_api.py): GET /api/terms, POST /api/terms/accept, and the `terms` block
 * every User carries. The text is the draft of data/terms/2026-12-12.md, so it is marked `draft: true`.
 *
 * A new version, with VITE_API_MOCKS=1: in the browser console run
 *     localStorage.setItem('glow.mockNewTerms', '1')
 * and 2027-01-15 becomes the current version at the next request (reload to be asked at once). Every fan is then asked
 * again, and a sign-up form opened before the switch gets 409 not_current_version. `localStorage.removeItem(...)` takes
 * it back. Who accepted which version is kept in sessionStorage, like the mock session; fan@glow.ro starts with
 * 2026-12-12 accepted.
 */
import type { MockAnswer, MockRoute } from '.';

export const NEW_TERMS_KEY = 'glow.mockNewTerms';
const ACCEPTED_KEY = 'glow.mockTermsAccepted';
const SEED: Record<string, string[]> = { u_fan001: ['2026-12-12'] };

const TITLE = 'Termenii și condițiile GLOW';
const SUMMARY = 'Orice clip făcut de GLOW poate fi folosit de festival (repostat, cu creditare)';
const TEXT = `> **CIORNĂ (draft): acesta nu este textul juridic final.** Textul final al termenilor va înlocui această ciornă.

GLOW transformă clipurile pe care le filmezi la Beach, Please! și NIBIRU în clipuri editate în stilul festivalului.

## Festivalul poate folosi clipurile făcute de GLOW

Orice clip făcut de GLOW poate fi folosit de festival, de exemplu repostat pe conturile festivalului, cu creditare.
Nu ți se cere acordul separat pentru fiecare clip: îl dai acceptând acești termeni.

## GLOW nu postează în locul tău

GLOW nu postează niciodată nimic în numele tău. Tu postezi clipul, iar apoi poți lega postarea TikTok în GLOW.

## Statisticile postărilor

Pentru postările pe care le legi în GLOW, GLOW urmărește vizualizările, aprecierile, comentariile și distribuirile.
Dacă alegi, GLOW urmărește și TikTok-urile tale de la festival postate fără GLOW, doar pentru analiză:
ele nu contează niciodată pentru perks.

## Ce păstrăm

GLOW păstrează clipurile pe care le încarci și clipurile pe care le editează.

## Când se schimbă termenii

Când apare o versiune nouă a termenilor, ți se cere să o accepți din nou.`;

const NEWER = `${TEXT}

## Ce e nou în această versiune (simulat)

- O versiune nouă, doar pentru probe (VITE_API_MOCKS=1).
- Textul de mai sus nu s-a schimbat.`;

const VERSIONS = [
  { version: '2026-12-12', title: TITLE, summary: SUMMARY, text_md: TEXT, draft: true },
  { version: '2027-01-15', title: TITLE, summary: SUMMARY, text_md: NEWER, draft: true },
];

/** The versions GLOW has now: the second only while the switch is on. Newest last, as on the server. */
const versions = () => (localStorage.getItem(NEW_TERMS_KEY) === '1' ? VERSIONS : VERSIONS.slice(0, 1));
const current = () => versions().at(-1)!;
const exists = (version: string) => versions().some((v) => v.version === version);

function acceptances(): Record<string, string[]> {
  const saved = sessionStorage.getItem(ACCEPTED_KEY);
  return saved ? JSON.parse(saved) : SEED;
}

/** Record that `userId` accepted `version` (sign-up, POST /api/terms/accept). */
export function acceptTermsFor(userId: string, version: string) {
  const all = acceptances();
  sessionStorage.setItem(ACCEPTED_KEY, JSON.stringify({ ...all, [userId]: [...new Set([...(all[userId] ?? []), version])] }));
}

/** `true` if `version` is the one sign-up and POST /api/terms/accept must send. */
export const isCurrentTerms = (version: unknown) => version === current().version;

/** The User's `terms` block: the current version and the newest accepted one GLOW still has (or null). */
export function termsOf(userId: string) {
  const accepted = (acceptances()[userId] ?? []).filter(exists).sort().at(-1) ?? null;
  return { current_version: current().version, accepted_version: accepted };
}

const notCurrent: MockAnswer = { status: 409, body: { code: 'not_current_version', detail: 'this is not the current version of the terms' } };
const signedOut: MockAnswer = { status: 401, body: { code: 'not_signed_in', detail: 'sign in first' } };
const notJson: MockAnswer = { status: 400, body: { code: 'invalid_request', detail: 'send the body as JSON, with Content-Type: application/json' } };

/** The routes, given who is signed in (mocks/auth.ts owns the mock session). */
export const termsMocks = (signedInId: () => string | null): MockRoute[] => [
  { method: 'GET', path: '/api/terms', answer: () => ({ body: current() }) },
  {
    method: 'POST',
    path: '/api/terms/accept',
    answer: ({ body }) => {
      const userId = signedInId();
      if (!userId) return signedOut;   // the server checks the session first, then the body
      if (body === null || body instanceof Blob || body instanceof FormData) return notJson;   // no JSON at all
      const version = typeof body === 'object' && !Array.isArray(body) ? (body as Record<string, unknown>).version : undefined;
      if (!isCurrentTerms(version)) return notCurrent;
      acceptTermsFor(userId, version as string);
      return { status: 204 };
    },
  },
];
