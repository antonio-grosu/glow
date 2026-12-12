/**
 * What a fan needs before uploading (BE-03): which festivals have an event with a ready reference recording, and the
 * checks on the clip and on the optional recording time. Without a ready reference GLOW cannot place a clip in the
 * concert, so such festivals are "în curând" and nothing is uploaded for them.
 */
import { getJson } from './api';
import { FESTIVALS, type Festival, type FestivalId } from './data';
import { bucharestToIso, isoToBucharest } from './time';

export interface FestivalEventSummary { id: string; name: string; stage: string; night: string; starts_at: string; ends_at: string; reference: 'ready' | 'processing' | 'none' }
export interface FestivalOption { id: FestivalId; name: string; family: Festival['family']; events: FestivalEventSummary[] | null }

const MATCH_MARGIN_MS = 3600 * 1000;
const EARLIEST = Date.UTC(2020, 0, 1);
export const MAX_CLIP_BYTES = 1024 ** 3;
export const CLIP_ACCEPT = '.mp4,.mov,.m4v,video/mp4,video/quicktime,video/x-m4v';
const CLIP_EXTENSIONS = ['.mp4', '.mov', '.m4v'];

export const fallbackFestivals = (): FestivalOption[] => FESTIVALS.map((f) => ({ id: f.id, name: f.name, family: f.family, events: null }));

export async function fetchFestivals(): Promise<FestivalOption[]> {
  return (await getJson<{ festivals: FestivalOption[] }>('/api/festivals')).festivals;
}

export const acceptsUploads = (festival: FestivalOption) => festival.events === null || festival.events.some((e) => e.reference === 'ready');

export function readyEventAt(festival: FestivalOption, iso: string): FestivalEventSummary | null {
  const at = Date.parse(iso);
  return festival.events?.find((e) => e.reference === 'ready' && Date.parse(e.starts_at) - MATCH_MARGIN_MS <= at && at <= Date.parse(e.ends_at) + MATCH_MARGIN_MS) ?? null;
}

export function checkClipFile(file: { name: string; size: number }): string | null {
  if (!CLIP_EXTENSIONS.some((ext) => file.name.toLowerCase().endsWith(ext))) return 'GLOW ia .mp4, .mov, .m4v.';
  if (file.size === 0) return 'Fișierul e gol.';
  if (file.size > MAX_CLIP_BYTES) return 'Clipul e mai mare de 1 GB.';
  return null;
}

export type RecordedAt = { iso: string | null } | { error: string };

export function checkRecordedAt(local: string, now = Date.now()): RecordedAt {
  if (!local) return { iso: null };
  const iso = bucharestToIso(local);
  if (!iso) return { error: 'Alege data și ora la care ai filmat.' };
  if (Date.parse(iso) > now) return { error: 'Ora nu poate fi în viitor.' };
  if (Date.parse(iso) < EARLIEST) return { error: 'Ora trebuie să fie după 1 ianuarie 2020.' };
  return { iso };
}

export const fileTime = (file: { lastModified: number }) => isoToBucharest(new Date(file.lastModified).toISOString());

/**
 * The fan's own time, or null: a time prefilled from the file's date is only a hint (often when the file was picked or
 * copied, not filmed). The server reads the video's own recording time and treats that as a hint too (BE-03).
 */
export const fanTime = (iso: string | null, fromFile: boolean) => (fromFile ? null : iso);

/** Uploads stay closed without a ready reference, or when the fan's own time matches no event with one. */
export const noReferenceFor = (option: FestivalOption, fanIso: string | null) =>
  !acceptsUploads(option) || (fanIso !== null && option.events !== null && !readyEventAt(option, fanIso));
