/** Events and their reference recordings (BE-17): staff create one event per stage and night, then upload its long recording. */
import { apiFetch, getJson } from './api';
import type { FestivalId } from './data';
import { bucharestToIso, isoToBucharest } from './time';
import { uploadFile, type UploadProgress } from './upload';

export type ReferenceStatus = 'uploading' | 'processing' | 'ready' | 'failed';
export type ReferenceState = ReferenceStatus | 'none';
export interface Reference {
  id: string;
  kind: 'video' | 'audio';
  duration_s: number | null;
  recording_started_at: string;
  status: ReferenceStatus;
  error: string | null;
  processing_s: number | null;
  covers: { from: string; to: string } | null;
}
export interface EventSet { artist: string; song: string | null; ref_start_s: number; ref_end_s: number }
export interface FestivalEvent { id: string; festival: FestivalId; stage: string; night: string; starts_at: string; ends_at: string; sets: EventSet[]; reference: Reference | null }
export type EventInput = Omit<FestivalEvent, 'id' | 'reference'>;

export const STATE_LABEL: Record<ReferenceState, string> = { none: 'fără înregistrare', uploading: 'se încarcă', processing: 'se procesează', ready: 'gata', failed: 'eroare' };
export const referenceState = (event: FestivalEvent): ReferenceState => event.reference?.status ?? 'none';
export const isInProgress = (event: FestivalEvent) => ['uploading', 'processing'].includes(referenceState(event));

const jsonRequest = (method: string, body: unknown): RequestInit => ({ method, body: JSON.stringify(body), headers: { 'Content-Type': 'application/json' } });

export async function listEvents(festival: FestivalId): Promise<FestivalEvent[]> {
  return (await getJson<{ events: FestivalEvent[] }>(`/api/staff/events?festival=${festival}`)).events;
}

export async function saveEvent(input: EventInput, id?: string): Promise<FestivalEvent> {
  const response = id
    ? await apiFetch(`/api/staff/events/${encodeURIComponent(id)}`, jsonRequest('PATCH', input))
    : await apiFetch('/api/staff/events', jsonRequest('POST', input));
  return response.json();
}

export async function uploadReference(eventId: string, file: File, recordingStartedAt: string, onProgress: UploadProgress, signal: AbortSignal): Promise<Reference> {
  const query = new URLSearchParams({ name: file.name, recording_started_at: recordingStartedAt });
  const url = `/api/staff/events/${encodeURIComponent(eventId)}/reference?${query}`;
  return (await uploadFile<{ reference: Reference }>(url, file, onProgress, signal)).reference;
}

export const REFERENCE_EXTENSIONS = ['.mp4', '.mov', '.m4v', '.wav', '.m4a', '.mp3'];
export const MAX_REFERENCE_BYTES = 10 * 1024 ** 3;

export function checkReferenceFile(file: { name: string; size: number }): string | null {
  if (!REFERENCE_EXTENSIONS.some((ext) => file.name.toLowerCase().endsWith(ext))) return 'Alege un video (.mp4, .mov, .m4v) sau un audio (.wav, .m4a, .mp3).';
  if (file.size === 0) return 'Fișierul e gol.';
  if (file.size > MAX_REFERENCE_BYTES) return 'Fișierul are peste 10 GB.';
  return null;
}

export function parseClock(text: string): number | null {
  const parts = text.trim().split(':');
  if (parts.length > 3 || parts.some((p) => !/^\d+$/.test(p))) return null;
  const numbers = parts.map(Number);
  if (numbers.slice(1).some((n) => n >= 60)) return null;
  return numbers.reduce((total, n) => total * 60 + n, 0);
}

export function formatClock(seconds: number): string {
  const s = Math.round(seconds);
  const [h, m, rest] = [Math.floor(s / 3600), Math.floor((s % 3600) / 60), s % 60];
  const pad = (n: number) => String(n).padStart(2, '0');
  return h ? `${h}:${pad(m)}:${pad(rest)}` : `${m}:${pad(rest)}`;
}

export interface SetDraft { artist: string; song: string; from: string; to: string }
export interface EventDraft { festival: FestivalId; stage: string; night: string; startsAt: string; endsAt: string; sets: SetDraft[] }
export type DraftErrors = Record<string, string>;

export const emptyDraft = (festival: FestivalId): EventDraft => ({ festival, stage: '', night: '', startsAt: '', endsAt: '', sets: [] });

export const draftOf = (event: FestivalEvent): EventDraft => ({
  festival: event.festival,
  stage: event.stage,
  night: event.night,
  startsAt: isoToBucharest(event.starts_at),
  endsAt: isoToBucharest(event.ends_at),
  sets: event.sets.map((s) => ({ artist: s.artist, song: s.song ?? '', from: formatClock(s.ref_start_s), to: formatClock(s.ref_end_s) })),
});

function checkSet(set: SetDraft, i: number, errors: DraftErrors): EventSet | null {
  const from = parseClock(set.from);
  const to = parseClock(set.to);
  if (!set.artist.trim()) errors[`sets.${i}.artist`] = 'Scrie artistul.';
  if (from === null) errors[`sets.${i}.from`] = 'Ora din înregistrare, de exemplu 1:02:14.';
  if (to === null) errors[`sets.${i}.to`] = 'Ora din înregistrare, de exemplu 1:58:00.';
  else if (from !== null && to <= from) errors[`sets.${i}.to`] = 'Setul trebuie să se termine după ce începe.';
  if (!set.artist.trim() || from === null || to === null || to <= from) return null;
  return { artist: set.artist.trim(), song: set.song.trim() || null, ref_start_s: from, ref_end_s: to };
}

export function checkDraft(draft: EventDraft): { input: EventInput } | { errors: DraftErrors } {
  const errors: DraftErrors = {};
  const startsAt = bucharestToIso(draft.startsAt);
  const endsAt = bucharestToIso(draft.endsAt);
  if (!draft.stage.trim()) errors.stage = 'Scrie scena.';
  if (!draft.night.trim()) errors.night = 'Scrie noaptea, de exemplu „Noaptea 4”.';
  if (!startsAt) errors.startsAt = 'Alege data și ora de început.';
  if (!endsAt) errors.endsAt = 'Alege data și ora de sfârșit.';
  else if (startsAt && endsAt <= startsAt) errors.endsAt = 'Evenimentul trebuie să se termine după ce începe.';
  const sets = draft.sets.map((set, i) => checkSet(set, i, errors));
  if (Object.keys(errors).length || !startsAt || !endsAt) return { errors };
  const input: EventInput = { festival: draft.festival, stage: draft.stage.trim(), night: draft.night.trim(), starts_at: startsAt, ends_at: endsAt, sets: sets as EventSet[] };
  return { input };
}
