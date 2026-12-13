/**
 * A crew's videos (BE-11, US-09): members drop their raw videos, SYNC places each on the concert, and the shared
 * timeline shows where friends filmed the same moment. CREW combines them (FE-10).
 */
import { ApiError, apiFetch, getJson } from './api';
import { uploadFile, type UploadProgress } from './upload';

export const CREW_CLIP_LIMIT = 20;
/** BE-11 lets a fan have this many crew videos waiting or syncing at once (every crew counted); more answer 429. */
export const IN_PROGRESS_LIMIT = 5;
export const POLL_MS = 3000;
/** While nothing syncs, a visible page still asks now and then, so a friend's new videos show up. */
export const IDLE_POLL_MS = 12000;

export type CrewClipStatus = 'waiting' | 'syncing' | 'placed' | 'not_placed' | 'failed';

export interface CrewClip {
  id: string;
  user: { user_id: string; display_name: string };
  original_name: string;
  duration_s: number | null;
  status: CrewClipStatus;
  sync: { status: string; confidence: number | null; artist: string | null; song: string | null; section: string | null } | null;
  master_start_s: number | null;
  master_end_s: number | null;
  poster_url: string | null;
  video_url: string;
  added_at: string;
  mine: boolean;
}

export interface Overlap { start_s: number; end_s: number; clip_ids: string[] }
export interface CrewTimeline {
  clips: CrewClip[];
  overlaps: Overlap[];
  can_combine: boolean;
  why_not: string | null;
  why_not_code: string | null;
  edits: unknown[];
}

const crewPath = (crewId: string) => `/api/groups/${encodeURIComponent(crewId)}`;

export const fetchTimeline = (crewId: string) => getJson<CrewTimeline>(`${crewPath(crewId)}/timeline`);

export const uploadCrewClip = (crewId: string, file: File, onProgress: UploadProgress, signal?: AbortSignal) =>
  uploadFile<CrewClip>(`${crewPath(crewId)}/clips?${new URLSearchParams({ name: file.name })}`, file, onProgress, signal);

export async function deleteCrewClip(crewId: string, clipId: string): Promise<void> {
  await apiFetch(`${crewPath(crewId)}/clips/${encodeURIComponent(clipId)}`, { method: 'DELETE' });
}

export const STATUS_LABEL: Record<CrewClipStatus, string> = {
  waiting: 'În așteptare',
  syncing: 'Se sincronizează',
  placed: 'Plasat',
  not_placed: 'Nu l-am găsit în concert',
  failed: 'Nu l-am putut sincroniza',
};

const inProgress = (clip: CrewClip) => clip.status === 'waiting' || clip.status === 'syncing';

/** SYNC still has work to do, so the timeline is asked again every POLL_MS. */
export const isSyncing = (timeline: CrewTimeline) => timeline.clips.some(inProgress);

/** How many more of my videos may be sent now without BE-11 answering 429 (it counts every crew; this page sees one). */
export const freeSlots = (timeline: CrewTimeline, sending: number) =>
  Math.max(0, IN_PROGRESS_LIMIT - timeline.clips.filter((clip) => clip.mine && inProgress(clip)).length - sending);

/** A broken upload or a server error may work on a second try; a refusal (type, size, duplicate, limit) will not. */
export const isRetryable = (error: unknown) => !(error instanceof ApiError) || error.status >= 500;

export const isQueueFull = (error: unknown) => error instanceof ApiError && error.code === 'too_many_in_progress';

const WHY_NOT: Record<string, string> = {
  need_two_videos: 'Aveți nevoie de cel puțin 2 clipuri filmate în același moment.',
  none_placed: 'Niciun videoclip nu e încă plasat în concert.',
  one_placed: 'Doar un videoclip e plasat în concert.',
  different_events: 'Videoclipurile plasate sunt din seri diferite.',
  overlap_too_short: 'Videoclipurile nu se suprapun cel puțin 3 s.',
};

/** Why the crew cannot combine yet, from BE-11's stable code; a new code shows BE-11's English sentence. */
export const whyNotText = ({ why_not, why_not_code }: Pick<CrewTimeline, 'why_not' | 'why_not_code'>) =>
  (why_not_code && WHY_NOT[why_not_code]) || why_not;

/** A time on the concert's timeline, as 00:12 or 1:02:14. */
export function concertTime(seconds: number): string {
  const whole = Math.max(0, Math.floor(seconds));
  const [h, m, s] = [Math.floor(whole / 3600), Math.floor((whole % 3600) / 60), whole % 60];
  const two = (n: number) => String(n).padStart(2, '0');
  return h ? `${h}:${two(m)}:${two(s)}` : `${two(m)}:${two(s)}`;
}

export const overlapText = (overlap: Overlap) => `${overlap.clip_ids.length} clipuri se suprapun ${concertTime(overlap.start_s)}–${concertTime(overlap.end_s)}`;

export interface Bar { clip: CrewClip; left: number; width: number }
export interface Band { overlap: Overlap; left: number; width: number }
export interface TimelineLayout { start_s: number; end_s: number; bars: Bar[]; bands: Band[] }

/** The placed videos as bars on one axis (percent of the stretch from the first start to the last end), and the overlaps as bands. */
export function timelineLayout(timeline: CrewTimeline): TimelineLayout | null {
  const placed = timeline.clips.filter((c) => c.status === 'placed' && c.master_start_s !== null && c.master_end_s !== null);
  if (!placed.length) return null;
  const start = Math.min(...placed.map((c) => c.master_start_s!));
  const end = Math.max(...placed.map((c) => c.master_end_s!));
  const span = Math.max(end - start, 1e-6);
  const percent = (from: number, to: number) => ({ left: ((from - start) / span) * 100, width: ((to - from) / span) * 100 });
  return {
    start_s: start,
    end_s: end,
    bars: [...placed].sort((a, b) => a.master_start_s! - b.master_start_s!).map((clip) => ({ clip, ...percent(clip.master_start_s!, clip.master_end_s!) })),
    bands: timeline.overlaps.map((overlap) => ({ overlap, ...percent(overlap.start_s, overlap.end_s) })),
  };
}
