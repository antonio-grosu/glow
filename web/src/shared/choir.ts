/**
 * CHOIR runs for staff (BE-24, US-22): pick an event and a part of the concert, see how many fans' phones cover it,
 * start one CHOIR clip from all of them, and credit the phones it used. Staff see fan labels and TikTok handles only.
 */
import { ApiError, apiFetch, getJson } from './api';
import { badgeOf, isWorking, type ClipSummary } from './clips';
import { formatClock } from './events';
import { count } from './format';

/** CHOIR needs at least this many phones on the part (BE-22). */
export const MIN_PHONES = 2;
export const POLL_MS = 5000;

/** A section of a song, as SYNC names it, or a stretch of the event's recording in seconds. */
export type ChoirPart = { section: string } | { from_s: number; to_s: number };
/** The part as CHOIR found it on the recording. */
export interface FoundPart { section: string | null; from_s: number; to_s: number; artist: string | null; song: string | null }
export interface Coverage { part: FoundPart; phones: number; usable: number; why_not: string | null; why_not_code?: 'no_phones' | 'one_phone' | 'too_few_usable' | null }
export interface Credit { fan_label: string; tiktok: string | null; seconds_on_screen: number }
export interface ChoirRun extends ClipSummary { part: FoundPart; credits: Credit[] }

/** SYNC's section names, in the order of a song, with the Romanian name and the name with its article. */
export const SECTIONS = [
  { id: 'chorus', name: 'Refren', the: 'refrenul' },
  { id: 'build-up', name: 'Build-up', the: 'build-up-ul' },
  { id: 'drop', name: 'Drop', the: 'drop-ul' },
  { id: 'break', name: 'Pauză', the: 'pauza' },
  { id: 'drop 2', name: 'Al doilea drop', the: 'al doilea drop' },
  { id: 'outro', name: 'Outro', the: 'outro-ul' },
] as const;

const eventPath = (eventId: string) => `/api/staff/events/${encodeURIComponent(eventId)}/choir`;

function partQuery(part: ChoirPart): URLSearchParams {
  if ('section' in part) return new URLSearchParams({ section: part.section });
  return new URLSearchParams({ from_s: String(part.from_s), to_s: String(part.to_s) });
}

export const fetchCoverage = (eventId: string, part: ChoirPart) => getJson<Coverage>(`${eventPath(eventId)}/coverage?${partQuery(part)}`);

export const fetchChoirRuns = async (eventId: string) => (await getJson<{ runs: ChoirRun[] }>(eventPath(eventId))).runs;

async function startChoirRun(eventId: string, part: ChoirPart): Promise<{ id: string }> {
  const response = await apiFetch(eventPath(eventId), { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ part }) });
  return response.json();
}

/** The CHOIR run to follow: a new one, or the event's run already queued or running (409 choir_run_in_progress names it). */
export async function choirRunToFollow(eventId: string, part: ChoirPart): Promise<string> {
  try {
    return (await startChoirRun(eventId, part)).id;
  } catch (error) {
    if (error instanceof ApiError && error.code === 'choir_run_in_progress' && typeof error.extra.id === 'string') return error.extra.id;
    throw error;
  }
}

/** A CHOIR run in the studio or the result, with its event so both can read the run from the event's CHOIR list. */
export const choirRunPath = (screen: 'studio' | 'result', id: string, eventId: string) =>
  `/${screen}/${encodeURIComponent(id)}?${new URLSearchParams({ choir: eventId })}`;

/** Where a run opens: the studio while it is being made or failed, the result once it is ready. */
export const choirOpenPath = (eventId: string, run: ChoirRun) => choirRunPath(badgeOf(run) === 'ready' ? 'result' : 'studio', run.id, eventId);

export const runInProgress = (runs: ChoirRun[]) => runs.find(isWorking) ?? null;

/** "refrenul" or "intervalul 0:14–0:20": what the part is called inside a sentence. */
export function partName(part: ChoirPart | FoundPart): string {
  if ('section' in part && part.section) return SECTIONS.find((s) => s.id === part.section)?.the ?? part.section;
  if ('from_s' in part) return `intervalul ${formatClock(part.from_s)}–${formatClock(part.to_s)}`;
  return 'partea aleasă';
}

/** "Refrenul «Talk» · Yeat" for a run in the event's CHOIR list. */
export function runTitle(run: ChoirRun): string {
  const name = partName(run.part);
  const capital = name.charAt(0).toUpperCase() + name.slice(1);
  return run.part.song ? `${capital} «${run.part.song}» · ${run.part.artist}` : capital;
}

export const canStart = (coverage: Coverage) => coverage.usable >= MIN_PHONES && coverage.why_not === null;

/** "5 telefoane acoperă refrenul", with the phones that filmed it but cannot be used. */
export function coverageText(coverage: Coverage): string {
  const covered = `${count(coverage.usable, 'telefon acoperă', 'telefoane acoperă')} ${partName(coverage.part)}`;
  const left = coverage.phones - coverage.usable;
  return left > 0 ? `${covered} · ${count(left, 'telefon nu poate fi folosit', 'telefoane nu pot fi folosite')}` : covered;
}

/** Why "Fă clipul CHOIR" is disabled; null when it is not. A refusal CHOIR explains in its own words is shown as sent. */
export function whyNotText(coverage: Coverage): string | null {
  const name = partName(coverage.part);
  // BE-24's why_not_code: "no phone filmed it" and "only one filmed it" are about the phones that filmed the part;
  // with several phones of which fewer than 2 are usable, say that instead (and CHOIR's own reasons follow).
  if (coverage.why_not_code === 'too_few_usable' || (coverage.why_not_code == null && coverage.phones > 1 && coverage.usable < MIN_PHONES)) {
    return `Doar ${count(coverage.usable, 'telefon din', 'telefoane din')} ${coverage.phones} care au filmat ${name} pot fi folosite.`;
  }
  if (coverage.why_not_code === 'no_phones' || coverage.usable === 0) return `Niciun telefon nu a filmat ${name}.`;
  if (coverage.why_not_code === 'one_phone' || coverage.usable < MIN_PHONES) return `Doar un telefon a filmat ${name}.`;
  return coverage.why_not;
}

/** "3,2 s pe ecran" in a credit. */
export const onScreen = (credit: Credit) => `${credit.seconds_on_screen.toFixed(1).replace('.', ',')} s pe ecran`;
