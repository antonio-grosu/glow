/**
 * BE-15 before it exists: the clips assigned to the mock staff account (Ana, staff@glow.ro), kept in memory until
 * the page reloads, and three colleagues' shares. Saving a review of the fan_04 clip fails (500), to see the rollback.
 * A fan gets 403 forbidden, as on the server.
 */
import type { MockAnswer, MockRoute } from '.';
import type { Decision, StaffClip, StaffShare } from '../staff';

const ME = 'u_staff01';
const signedIn = () => sessionStorage.getItem('glow.mockSession');
const error = (status: number, code: string, detail: string): MockAnswer => ({ status, body: { detail, code } });
const EVENT = { id: 'beachplease-2026-n4-main', name: 'Beach, Please! 2026', stage: 'Main Stage', night: 'Noaptea 4' };

function clip(media: string, minute: number, festival: 'beachplease' | 'galaxia', fan: string, review: StaffClip['review'] = null): StaffClip {
  const at = `2026-07-09T21:${String(minute).padStart(2, '0')}:00Z`;
  return {
    id: `${media}_20261212-${minute}_staff`, kind: 'solo', original_name: `${media}.mp4`, festival, event: festival === 'beachplease' ? EVENT : null,
    recorded_at: at, status: 'finished', ok: true, error: null, created_at: at, finished_at: at, duration_s: 16.6,
    sync: { status: 'ok', artist: 'Yeat', song: 'Talk', section: 'chorus' }, caption: 'POV: ai țipat când a venit drop-ul la Yeat',
    poster_url: `/media/${media}.jpg`, before_url: `/media/${media}.mp4`, after_url: '/media/glow_fan_01.mp4', download_url: '/media/glow_fan_01.mp4',
    fan_label: fan, fan_tiktok: fan === 'Fan #3f9a' ? '@andra.cst' : null, review, posts: [],
  };
}

const clips: StaffClip[] = [
  clip('fan_06', 46, 'beachplease', 'Fan #3f9a'),
  clip('fan_05', 45, 'galaxia', 'Fan #b21c'),
  clip('fan_04', 44, 'beachplease', 'Fan #77e0'),
  clip('fan_03', 43, 'beachplease', 'Fan #3f9a'),
  clip('fan_02', 42, 'galaxia', 'Fan #0d4f', { status: 'approved', note: null, by: { display_name: 'Ana' }, at: '2026-07-09T22:10:00Z' }),
  clip('fan_01', 41, 'beachplease', 'Fan #b21c', { status: 'rejected', note: 'Prea întunecat la început.', by: { display_name: 'Ana' }, at: '2026-07-09T22:05:00Z' }),
  clip('fan_06', 40, 'beachplease', 'Fan #5a11', { status: 'approved', note: 'Bun pentru repost.', by: { display_name: 'Ana' }, at: '2026-07-09T22:00:00Z' }),
];

const openCount = () => clips.filter((c) => !c.review).length;
const forbidden = () => (signedIn() === ME ? null : error(403, 'forbidden', 'only festival staff can do this'));

function queue(query: URLSearchParams): MockAnswer {
  const status = query.get('status');
  if (status && !['new', 'approved', 'rejected'].includes(status)) return error(400, 'bad_status', 'status must be one of new, approved, rejected');
  const festival = query.get('festival');
  const limit = Number(query.get('limit') ?? 20);
  const matching = clips.filter((c) => (!status || (c.review?.status ?? 'new') === status) && (!festival || c.festival === festival));
  const before = query.get('before');
  const start = before ? matching.findIndex((c) => c.id === before) + 1 : 0;
  const shown = matching.slice(start, start + limit);
  return { body: { clips: shown, next: start + limit < matching.length ? shown[shown.length - 1].id : null, open_count: openCount() } };
}

function review(id: string, body: unknown): MockAnswer {
  const { review_status: decision, note } = (body ?? {}) as { review_status?: string; note?: string | null };
  if (decision !== 'approved' && decision !== 'rejected') return error(400, 'bad_review_status', 'review_status must be approved or rejected');
  if (typeof note === 'string' && note.trim().length > 500) return error(400, 'note_too_long', 'the note can have at most 500 characters');
  const found = clips.find((c) => c.id === id);
  if (!found) return error(404, 'not_found', `no clip '${id}' assigned to you`);
  if (found.original_name === 'fan_04.mp4') return error(500, 'internal_error', 'something went wrong on the GLOW server');
  found.review = { status: decision as Decision, note: note?.trim() || null, by: { display_name: 'Ana' }, at: new Date().toISOString() };
  return { body: found };
}

function workload(): MockAnswer {
  const reviewed = clips.length - openCount();
  const staff: StaffShare[] = [
    { user_id: ME, display_name: 'Ana', active: true, open: openCount(), reviewed },
    { user_id: 'u_staff02', display_name: 'Mihai', active: true, open: 3, reviewed: 4 },
    { user_id: 'u_staff03', display_name: 'Ioana', active: false, open: 0, reviewed: 6 },
  ];
  return { body: { staff } };
}

export const staffMocks: MockRoute[] = [
  { method: 'GET', path: '/api/staff/clips', answer: ({ query }) => forbidden() ?? queue(query) },
  { method: 'PATCH', path: '/api/staff/clips/:id', answer: ({ params, body }) => forbidden() ?? review(params.id, body) },
  { method: 'GET', path: '/api/staff/workload', answer: () => forbidden() ?? workload() },
];
