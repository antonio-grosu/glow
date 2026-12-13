/**
 * BE-11 and BE-13 on the crew page: each crew's videos and edits, kept in memory until the page reloads (or
 * resetCrewClipsMock()). "Gașca de la gard" starts with two friends' videos that overlap 10.4 s; a dropped video waits
 * 1.5 s, syncs for 2.5 s, then is placed where the test phones fan_01…fan_06 really are (footage/ground_truth.json), or
 * not found in the concert for any other name. As BE-11: at most 5 of a fan's videos waiting or syncing (429), the same
 * file once per crew (here by name and size, BE-11 by content hash). A crew edit is queued for 1 s, made for 5 s, then
 * finished with the placeholder media; following it live in the studio needs the real backend.
 */
import type { CrewClip, CrewEdit, CrewTimeline, Overlap } from '../crewClips';
import { CREW_CLIP_LIMIT, IN_PROGRESS_LIMIT } from '../crewClips';
import type { MockAnswer, MockRoute } from '.';

const WAIT_MS = 1500;
const SYNC_MS = 4000;
const QUEUED_MS = 1000;
const EDIT_MS = 6000;
const PHONES: Record<string, [number, number]> = {
  fan_01: [1, 25], fan_02: [3, 23], fan_03: [12, 22.4], fan_04: [12, 22.4], fan_05: [12, 22.4], fan_06: [12, 22.4],
};

const me = () => sessionStorage.getItem('glow.mockSession') ?? 'u_fan001';
const error = (status: number, code: string, detail: string): MockAnswer => ({ status, body: { detail, code } });

interface Stored { clip: CrewClip; addedMs: number; size: number }
const byCrew = new Map<string, Stored[]>();
interface StoredEdit { id: string; startedBy: string; startedMs: number }
const editsByCrew = new Map<string, StoredEdit[]>();
let timelineRequests = 0;

function stored(id: string, user_id: string, display_name: string, name: string, addedMs: number, size = 0): Stored {
  const base = `/api/groups/g_gard01/clips/${id}`;
  return {
    addedMs, size,
    clip: {
      id, user: { user_id, display_name }, original_name: name, duration_s: null, status: 'waiting', sync: null, master_start_s: null, master_end_s: null,
      poster_url: null, video_url: `${base}/video`, added_at: new Date(addedMs).toISOString(), mine: false,
    },
  };
}

/** Back to the seed, so tests do not depend on each other's order. */
export function resetCrewClipsMock() {
  byCrew.clear();
  editsByCrew.clear();
  byCrew.set('g_gard01', [stored('gc_mihai002', 'u_m3p9', 'Mihai', 'fan_02.mp4', 0), stored('gc_x7k2003', 'u_x7k2', 'Fan #x7k2', 'fan_03.mp4', 0)]);
  timelineRequests = 0;
}
resetCrewClipsMock();

export const crewTimelineRequests = () => timelineRequests;

function progressed({ clip, addedMs }: Stored, now: number): CrewClip {
  const elapsed = now - addedMs;
  const mine = clip.user.user_id === me();
  if (elapsed < WAIT_MS) return { ...clip, mine, status: 'waiting' };
  if (elapsed < SYNC_MS) return { ...clip, mine, status: 'syncing' };
  const placed = PHONES[clip.original_name.replace(/\.[^.]+$/, '')];
  if (!placed) return { ...clip, mine, status: 'not_placed', duration_s: 14, sync: { status: 'not_found', confidence: 0.1, artist: null, song: null, section: null } };
  const [start, end] = placed;
  return {
    ...clip, mine, status: 'placed', duration_s: end - start, master_start_s: start, master_end_s: end,
    sync: { status: 'ok', confidence: 0.97, artist: 'Travis Scott', song: 'FE!N', section: 'chorus' },
  };
}

/** Stretches covered by 2+ placed videos, split where the set of videos changes (as BE-11). */
function overlaps(clips: CrewClip[]): Overlap[] {
  const placed = clips.filter((c) => c.status === 'placed');
  const points = [...new Set(placed.flatMap((c) => [c.master_start_s!, c.master_end_s!]))].sort((a, b) => a - b);
  const pieces: Overlap[] = [];
  for (let i = 0; i + 1 < points.length; i++) {
    const [a, b] = [points[i], points[i + 1]];
    const ids = placed.filter((c) => c.master_start_s! <= a && b <= c.master_end_s!).map((c) => c.id);
    const last = pieces[pieces.length - 1];
    if (ids.length < 2) continue;
    if (last && last.end_s === a && last.clip_ids.join() === ids.join()) last.end_s = b;
    else pieces.push({ start_s: a, end_s: b, clip_ids: ids });
  }
  return pieces;
}

const WHY_NOT: Record<string, string> = {
  need_two_videos: 'Drop at least 2 videos filmed at the same moment',
  none_placed: 'No video is placed on the concert yet',
  one_placed: 'Only one video is placed',
  overlap_too_short: 'Your videos do not overlap for 3 s',
};

function whyNotCode(clips: CrewClip[], pieces: Overlap[]): string | null {
  const placed = clips.filter((c) => c.status === 'placed');
  if (clips.length < 2) return 'need_two_videos';
  if (!placed.length) return 'none_placed';
  if (placed.length === 1) return 'one_placed';
  if (!pieces.some((p) => p.end_s - p.start_s >= 3)) return 'overlap_too_short';
  return null;
}

function editNow({ id, startedBy, startedMs }: StoredEdit, now: number): CrewEdit {
  const at = new Date(startedMs).toISOString();
  const status = now - startedMs < QUEUED_MS ? 'queued' : now - startedMs < EDIT_MS ? 'processing' : 'finished';
  const done = status === 'finished';
  return {
    id, kind: 'crew', original_name: '01_gc_mihai002.mp4', festival: 'beachplease',
    event: { id: 'beachplease-2026-n4-main', name: 'Beach, Please! 2026', stage: 'Main Stage', night: 'Noaptea 4' },
    recorded_at: null, status, ok: done ? true : null, error: null, created_at: at, finished_at: done ? at : null, duration_s: done ? 16.6 : null,
    sync: done ? { status: 'ok', artist: 'Travis Scott', song: 'FE!N', section: 'chorus' } : null, caption: null,
    poster_url: done ? '/media/glow_fan_01.jpg' : null, before_url: '/media/fan_02.mp4',
    after_url: done ? '/media/glow_fan_01.mp4' : null, download_url: done ? '/media/glow_fan_01.mp4' : null, posts: [],
    started_by_me: startedBy === me(), error_code: null,
  };
}

const edits = (crewId: string, now: number) => (editsByCrew.get(crewId) ?? []).map((e) => editNow(e, now)).reverse();

function timeline(crewId: string): CrewTimeline {
  timelineRequests += 1;
  const now = Date.now();
  const clips = (byCrew.get(crewId) ?? []).map((s) => progressed(s, now));
  const pieces = overlaps(clips);
  const code = whyNotCode(clips, pieces);
  return { clips, overlaps: pieces, can_combine: code === null, why_not: code && WHY_NOT[code], why_not_code: code, edits: edits(crewId, now) };
}

function startEdit(crewId: string): MockAnswer {
  const now = Date.now();
  const running = edits(crewId, now).find((e) => e.status === 'queued' || e.status === 'processing');
  if (running) return { status: 409, body: { detail: "your crew's edit is already being made: follow it", code: 'crew_run_in_progress', id: running.id } };
  const { why_not, why_not_code } = timeline(crewId);
  if (why_not_code) return { status: 409, body: { detail: why_not, code: 'cannot_combine', why_not, why_not_code } };
  const id = `crew_${crewId}_${Math.random().toString(16).slice(2, 8)}`;
  editsByCrew.set(crewId, [...(editsByCrew.get(crewId) ?? []), { id, startedBy: me(), startedMs: now }]);
  return { status: 201, body: { id } };
}

function add(crewId: string, name: string, body: unknown): MockAnswer {
  const clips = byCrew.get(crewId) ?? [];
  const size = body instanceof Blob ? body.size : 0;
  if (clips.length >= CREW_CLIP_LIMIT) return error(409, 'group_clip_limit', `a crew holds at most ${CREW_CLIP_LIMIT} videos`);
  if (clips.some((s) => s.clip.original_name === name && s.size === size)) return error(409, 'duplicate_clip', 'this video is already in the crew');
  const now = Date.now();
  const mineInProgress = [...byCrew.values()].flat().filter((s) => s.clip.user.user_id === me() && now - s.addedMs < SYNC_MS).length;
  if (mineInProgress >= IN_PROGRESS_LIMIT) return error(429, 'too_many_in_progress', `you already have ${IN_PROGRESS_LIMIT} crew videos waiting for SYNC: wait until one is placed`);
  const added = stored(`gc_${Math.random().toString(36).slice(2, 10)}`, me(), 'Andra Popescu', name, now, size);
  added.clip.video_url = `/api/groups/${crewId}/clips/${added.clip.id}/video`;
  byCrew.set(crewId, [...clips, added]);
  return { status: 201, body: progressed(added, Date.now()) };
}

function remove(crewId: string, clipId: string): MockAnswer {
  const clips = byCrew.get(crewId) ?? [];
  const found = clips.find((s) => s.clip.id === clipId);
  if (!found) return error(404, 'not_found', 'no such video');
  if (found.clip.user.user_id !== me()) return error(403, 'not_yours', 'only the member who added a video can remove it');
  byCrew.set(crewId, clips.filter((s) => s !== found));
  return { status: 204 };
}

export const crewClipsMocks: MockRoute[] = [
  { method: 'GET', path: '/api/groups/:id/timeline', answer: ({ params }) => ({ body: timeline(params.id) }) },
  { method: 'POST', path: '/api/groups/:id/clips', answer: ({ params, query, body }) => add(params.id, query.get('name') ?? 'video.mp4', body) },
  { method: 'DELETE', path: '/api/groups/:id/clips/:clipId', answer: ({ params }) => remove(params.id, params.clipId) },
  { method: 'POST', path: '/api/groups/:id/runs', answer: ({ params }) => startEdit(params.id) },
];
