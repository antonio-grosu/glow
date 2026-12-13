/**
 * The fan's clips from the API (BE-04, BE-05): "Clipurile mele", one clip, and a failed clip sent again. A clip id
 * from the server is followed live in the studio; the placeholder ids (fan_01…, choir) keep the simulated demo.
 */
import { useEffect, useState } from 'react';
import { ApiError, apiFetch, getJson } from './api';
import type { RunStart } from './backend';
import { CLIPS, GALLERY } from './data';
import type { Post } from './posts';

export type ClipStatus = 'queued' | 'processing' | 'finished' | 'failed';
export type ClipBadge = 'working' | 'ready' | 'failed';

export interface ClipEvent { id: string; name: string; stage: string; night: string }

export interface ClipSummary {
  id: string;
  kind: 'solo' | 'crew' | 'choir';
  original_name: string;
  festival: string;
  event: ClipEvent | null;
  recorded_at: string | null;
  status: ClipStatus;
  ok: boolean | null;
  error: string | null;
  created_at: string;
  finished_at: string | null;
  duration_s: number | null;
  sync: { status: string; artist: string | null; song: string | null; section: string | null } | null;
  caption: string | null;
  poster_url: string | null;
  /** null: a crew edit none of whose videos is still in the crew. */
  before_url: string | null;
  after_url: string | null;
  download_url: string | null;
  posts: Post[];
}

export interface ClipPage { clips: ClipSummary[]; next: string | null }

export const PAGE_SIZE = 50;
export const POLL_MS = 5000;

export const BADGE: Record<ClipBadge, string> = { working: 'În lucru', ready: 'Gata', failed: 'Eșuat' };

export function badgeOf(clip: Pick<ClipSummary, 'status' | 'ok'>): ClipBadge {
  if (clip.status === 'queued' || clip.status === 'processing') return 'working';
  return clip.status === 'finished' && clip.ok ? 'ready' : 'failed';
}

export const isWorking = (clip: ClipSummary) => badgeOf(clip) === 'working';

/** Only a clip whose run failed can be sent again; a finished edit that broke the rules cannot. */
export const canRetry = (clip: ClipSummary) => clip.status === 'failed';

export function whyFailed(clip: ClipSummary): string {
  if (clip.status === 'failed') return 'Agenții nu au putut termina clipul.';
  return 'Montajul nu a trecut verificările GLOW.';
}

export const isPlaceholderClip = (id: string) => id === 'choir' || id === 'crew' || GALLERY.includes(id) || CLIPS.some((clip) => clip.id === id);

export function fetchClips(before: string | null = null): Promise<ClipPage> {
  const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
  if (before) query.set('before', before);
  return getJson<ClipPage>(`/api/clips?${query}`);
}

export const fetchClip = (id: string) => getJson<ClipSummary>(`/api/clips/${encodeURIComponent(id)}`);

export async function retryClip(id: string): Promise<void> {
  await apiFetch(`/api/runs/${encodeURIComponent(id)}/retry`, { method: 'POST' });
}

/** The next page added after the clips already shown; a clip that moved between pages is kept once. */
export function appendPage(shown: ClipSummary[], page: ClipSummary[]): ClipSummary[] {
  const known = new Set(shown.map((clip) => clip.id));
  return [...shown, ...page.filter((clip) => !known.has(clip.id))];
}

/** The clips with the fresh copies of the ones that were polled. */
export const withUpdates = (shown: ClipSummary[], fresh: ClipSummary[]) =>
  shown.map((clip) => fresh.find((update) => update.id === clip.id) ?? clip);

const TIME = new Intl.DateTimeFormat('ro-RO', { timeZone: 'Europe/Bucharest', day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });

/** "10 iul. · 00:41": when it was filmed, else when it was uploaded, in Romanian time. */
export function whenOf(clip: Pick<ClipSummary, 'recorded_at' | 'created_at'>): string {
  const parts = Object.fromEntries(TIME.formatToParts(new Date(clip.recorded_at ?? clip.created_at)).map((p) => [p.type, p.value]));
  return `${parts.day} ${parts.month} · ${parts.hour}:${parts.minute}`;
}

export const whereOf = (clip: Pick<ClipSummary, 'event'>) => (clip.event ? `${clip.event.stage} · ${clip.event.night}` : 'Eveniment nesigur');

export const titleOf = (clip: Pick<ClipSummary, 'sync' | 'original_name'>) =>
  clip.sync?.status === 'ok' && clip.sync.song ? `«${clip.sync.song}» · ${clip.sync.artist}` : clip.original_name;

export const runOf = (clip: ClipSummary): RunStart => ({ id: clip.id, event: clip.event, recorded_at: clip.recorded_at, recorded_at_source: null });

export type ServerClip = { state: 'loading' } | { state: 'found'; clip: ClipSummary } | { state: 'missing' } | { state: 'error'; error: unknown };

/** One of the user's clips; "missing" for an id that is not one of them (the API never says which). */
export function useServerClip(id: string): ServerClip {
  const [found, setFound] = useState<ServerClip>({ state: 'loading' });
  useEffect(() => {
    let active = true;
    setFound({ state: 'loading' });
    fetchClip(id).then(
      (clip) => { if (active) setFound({ state: 'found', clip }); },
      (error: unknown) => { if (active) setFound(error instanceof ApiError && error.status === 404 ? { state: 'missing' } : { state: 'error', error }); },
    );
    return () => { active = false; };
  }, [id]);
  return found;
}
