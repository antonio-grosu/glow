/**
 * The staff review queue (BE-15, US-12): the GLOW clips assigned to me, approve or reject each for repost, and every
 * colleague's share. Staff never see who the fan is: only "Fan #3f9a" and, once known, the fan's TikTok @handle.
 */
import { apiFetch, getJson } from './api';
import type { ClipSummary } from './clips';
import type { FestivalId } from './data';

export type ReviewStatus = 'new' | 'approved' | 'rejected';
export type Decision = Exclude<ReviewStatus, 'new'>;

export interface Review { status: Decision; note: string | null; by: { display_name: string | null }; at: string }
export interface StaffPost { url: string; latest: { views: number; shares: number } | null; source: string }
export interface StaffClip extends Omit<ClipSummary, 'posts'> {
  fan_label: string;
  fan_tiktok: string | null;
  review: Review | null;
  posts: StaffPost[];
}
export interface Queue { clips: StaffClip[]; next: string | null; open_count: number }
export interface Filters { status: ReviewStatus | null; festival: FestivalId | null }
export interface StaffShare { user_id: string; display_name: string | null; active: boolean; open: number; reviewed: number }

export const PAGE_SIZE = 20;
export const MAX_NOTE_CHARS = 500;
export const STATUS_WORD: Record<ReviewStatus, string> = { new: 'Nou', approved: 'Aprobat', rejected: 'Respins' };

export const statusOf = (clip: Pick<StaffClip, 'review'>): ReviewStatus => clip.review?.status ?? 'new';

export function queueUrl(filters: Filters, before: string | null = null): string {
  const query = new URLSearchParams({ limit: String(PAGE_SIZE) });
  if (filters.status) query.set('status', filters.status);
  if (filters.festival) query.set('festival', filters.festival);
  if (before) query.set('before', before);
  return `/api/staff/clips?${query}`;
}

export const fetchQueue = (filters: Filters, before: string | null = null) => getJson<Queue>(queueUrl(filters, before));

export async function reviewClip(clipId: string, decision: Decision, note: string): Promise<StaffClip> {
  const response = await apiFetch(`/api/staff/clips/${encodeURIComponent(clipId)}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ review_status: decision, note: note.trim() || null }),
  });
  return response.json();
}

export const fetchWorkload = async () => (await getJson<{ staff: StaffShare[] }>('/api/staff/workload')).staff;

export const noteProblem = (note: string) => (note.trim().length > MAX_NOTE_CHARS ? `Nota poate avea cel mult ${MAX_NOTE_CHARS} de caractere.` : null);

/**
 * The queue as it will be once the decision is saved, shown at once (optimistic): the clip gets the review, the
 * counter of clips still to review drops when a new clip is decided, and a clip that no longer matches the status
 * filter leaves the list. Keep the queue from before to roll back if saving fails.
 */
export function withReview(queue: Queue, clipId: string, decision: Decision, note: string, me: string | null, filters: Filters, now: string): Queue {
  const clip = queue.clips.find((c) => c.id === clipId);
  if (!clip) return queue;
  const reviewed: StaffClip = { ...clip, review: { status: decision, note: note.trim() || null, by: { display_name: me }, at: now } };
  const stillShown = !filters.status || filters.status === decision;
  return {
    ...queue,
    clips: stillShown ? queue.clips.map((c) => (c.id === clipId ? reviewed : c)) : queue.clips.filter((c) => c.id !== clipId),
    open_count: statusOf(clip) === 'new' ? Math.max(0, queue.open_count - 1) : queue.open_count,
  };
}

/** The server's copy of a reviewed clip replaces the optimistic one. */
export const withSaved = (queue: Queue, saved: StaffClip): Queue => ({ ...queue, clips: queue.clips.map((c) => (c.id === saved.id ? saved : c)) });

/** A failed save undone for that clip only: its version from before comes back, in its place, and counts as open again. */
export function withRollback(queue: Queue, original: StaffClip, index: number): Queue {
  const current = queue.clips.find((c) => c.id === original.id);
  const clips = current
    ? queue.clips.map((c) => (c.id === original.id ? original : c))
    : [...queue.clips.slice(0, index), original, ...queue.clips.slice(index)];
  const counted = statusOf(original) === 'new' && (!current || statusOf(current) !== 'new');
  return { ...queue, clips, open_count: counted ? queue.open_count + 1 : queue.open_count };
}

/** The next page after the clips shown; a clip already shown is kept once. The counter and cursor come from the page. */
export function withPage(queue: Queue, page: Queue): Queue {
  const known = new Set(queue.clips.map((c) => c.id));
  return { ...page, clips: [...queue.clips, ...page.clips.filter((c) => !known.has(c.id))] };
}
