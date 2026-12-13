/**
 * BE-24's CHOIR runs for staff, kept in memory until the page reloads (or resetChoirMock()). The event "Main Stage ·
 * Noaptea 4" (ev_1) holds the six test phones fan_01…fan_06 where they really are on the synthetic concert
 * (footage/ground_truth.json), with the sections of "Talk" from footage/metadata.json; fan_06's owner has not accepted
 * the terms' usage clause, so 5 of the 6 phones on the chorus can be used. Any other event has no fan clips. A run is
 * queued for 1 s, made for 5 s, then finished with the placeholder CHOIR media; following it live in the studio needs
 * the real backend.
 */
import { mockSessionRole } from './auth';
import { mockEvent } from './events';
import type { RunInput } from '../pipeline';
import type { ChoirRun, Credit, FoundPart } from '../choir';
import type { MockAnswer, MockRoute } from '.';

const QUEUED_MS = 1000;
const RUN_MS = 6000;
const EVENT = { id: 'ev_1', name: 'Beach, Please! 2027', stage: 'Main Stage', night: 'Noaptea 4' };
const SECTIONS: Record<string, [number, number]> = {
  'build-up': [0, 10], drop: [10, 14], chorus: [14, 19.6], break: [19.6, 20.4], 'drop 2': [20.4, 24], outro: [24, 26],
};

// BE-24: credit labels are the run's own (Fan 1…N), never the review queue's Fan #<hash>; tiktok is null until an
// account is verified (BE-08).
interface Phone { fan_label: string; tiktok: string | null; from_s: number; to_s: number; usageClause: boolean }
const PHONES: Phone[] = [
  { fan_label: 'Fan 1', tiktok: null, from_s: 1, to_s: 25, usageClause: true },
  { fan_label: 'Fan 2', tiktok: null, from_s: 3, to_s: 23, usageClause: true },
  { fan_label: 'Fan 3', tiktok: null, from_s: 12, to_s: 22.4, usageClause: true },
  { fan_label: 'Fan 4', tiktok: null, from_s: 12, to_s: 22.4, usageClause: true },
  { fan_label: 'Fan 5', tiktok: null, from_s: 12, to_s: 22.4, usageClause: true },
  { fan_label: 'Fan 6', tiktok: null, from_s: 12, to_s: 22.4, usageClause: false },
];

interface StoredRun { id: string; part: FoundPart; startedMs: number }
const runsByEvent = new Map<string, StoredRun[]>();

const error = (status: number, code: string, detail: string, extra: Record<string, unknown> = {}): MockAnswer => ({ status, body: { detail, code, ...extra } });

function findPart(query: URLSearchParams | Record<string, unknown>): FoundPart | null {
  const read = (key: string) => (query instanceof URLSearchParams ? query.get(key) : query[key]);
  const section = read('section');
  if (typeof section === 'string') {
    const span = SECTIONS[section];
    return span ? { section, from_s: span[0], to_s: span[1], artist: 'Yeat', song: 'Talk' } : null;
  }
  const [from, to] = [Number(read('from_s')), Number(read('to_s'))];
  return Number.isFinite(from) && Number.isFinite(to) && from >= 0 && to > from ? { section: null, from_s: from, to_s: to, artist: null, song: null } : null;
}

const covering = (eventId: string, part: FoundPart) =>
  (eventId === EVENT.id ? PHONES : []).filter((p) => p.from_s <= part.from_s && part.to_s <= p.to_s);

function coverage(eventId: string, part: FoundPart) {
  const phones = covering(eventId, part);
  const usable = phones.filter((p) => p.usageClause).length;
  return { part, phones: phones.length, usable, why_not: usable < 2 ? `only ${usable} phone(s) cover the part; CHOIR needs 2` : null };
}

function credits(eventId: string, part: FoundPart): Credit[] {
  const used = covering(eventId, part).filter((p) => p.usageClause);
  const seconds = (part.to_s - part.from_s) / used.length;
  return used.map(({ fan_label, tiktok }) => ({ fan_label, tiktok, seconds_on_screen: Math.round(seconds * 10) / 10 }));
}

function runNow(eventId: string, { id, part, startedMs }: StoredRun, now: number): ChoirRun {
  const at = new Date(startedMs).toISOString();
  const status = now - startedMs < QUEUED_MS ? 'queued' : now - startedMs < RUN_MS ? 'processing' : 'finished';
  const done = status === 'finished';
  return {
    id, kind: 'choir', original_name: '04_fan_04.mp4', festival: 'beachplease', event: EVENT, recorded_at: null, status, ok: done ? true : null, error: null,
    created_at: at, finished_at: done ? at : null, duration_s: done ? 7.6 : null, sync: done ? { status: 'ok', artist: 'Yeat', song: 'Talk', section: part.section } : null,
    caption: null, poster_url: done ? '/media/choir.jpg' : null, before_url: '/media/fan_04.mp4', after_url: done ? '/media/choir.mp4' : null,
    download_url: done ? '/media/choir.mp4' : null, posts: [], part, credits: done ? credits(eventId, part) : [],
  };
}

const runs = (eventId: string, now: number) => (runsByEvent.get(eventId) ?? []).map((r) => runNow(eventId, r, now)).reverse();

/** Back to the seed (one finished chorus clip on ev_1), so tests do not depend on each other's order. */
export function resetChoirMock() {
  runsByEvent.clear();
  runsByEvent.set(EVENT.id, [{ id: 'choir_ev1_seed', part: findPart({ section: 'chorus' })!, startedMs: Date.now() - RUN_MS }]);
}
resetChoirMock();

function start(eventId: string, body: unknown): MockAnswer {
  const part = findPart(((body as { part?: Record<string, unknown> } | null)?.part) ?? {});
  if (!part) return error(400, 'bad_part', 'the part needs a section or from_s < to_s');
  const now = Date.now();
  const running = runs(eventId, now).find((r) => r.status === 'queued' || r.status === 'processing');
  if (running) return error(409, 'choir_run_in_progress', "this event's CHOIR clip is already being made: follow it", { id: running.id });
  const { why_not } = coverage(eventId, part);
  if (why_not) return error(409, 'not_enough_phones', why_not, { why_not });
  const id = `choir_${eventId}_${Math.random().toString(16).slice(2, 8)}`;
  runsByEvent.set(eventId, [...(runsByEvent.get(eventId) ?? []), { id, part, startedMs: now }]);
  return { status: 201, body: { id } };
}

const routes: MockRoute[] = [
  {
    method: 'GET',
    path: '/api/staff/events/:id/choir/coverage',
    answer: ({ params, query }) => {
      const part = findPart(query);
      return part ? { body: coverage(params.id, part) } : error(400, 'bad_part', 'the part needs a section or from_s < to_s');
    },
  },
  { method: 'GET', path: '/api/staff/events/:id/choir', answer: ({ params }) => ({ body: { runs: runs(params.id, Date.now()) } }) },
  { method: 'POST', path: '/api/staff/events/:id/choir', answer: ({ params, body }) => start(params.id, body) },
];

export const choirMocks: MockRoute[] = routes.map((route) => ({
  ...route,
  answer: (request) => {
    const role = mockSessionRole();
    if (!role) return error(401, 'not_signed_in', 'sign in first');
    if (role !== 'staff') return error(403, 'forbidden', 'staff only');
    if (!mockEvent(request.params.id)) return error(404, 'not_found', 'event not found');
    return route.answer(request);
  },
}));

export function mockChoirInput(id: string): RunInput | null {
  for (const [eventId, runs] of runsByEvent) {
    const run = runs.find((run) => run.id === id);
    if (!run) continue;
    const phones = covering(eventId, run.part).filter((phone) => phone.usageClause);
    if (!phones.length) return null;
    const duration = run.part.to_s - run.part.from_s;
    const shot = duration / phones.length;
    return {
      sync: null, sent: null, hook: null,
      edl: {
        output: { width: 1080, height: 1920, fps: 30 },
        segments: phones.map((phone, i) => ({ source: `fan:phone_${i + 1}.mp4`, in_s: run.part.from_s + i * shot - phone.from_s, out_s: run.part.from_s + (i + 1) * shot - phone.from_s, speed: 1, at_s: i * shot, master_in: run.part.from_s + i * shot, reason: 'Date simulate pentru previzualizarea CHOIR', audio: {} })),
        overlays: [], metrics: { fan_pov_ratio: 1, duration_s: duration, cuts: phones.length - 1 },
      },
    };
  }
  return null;
}
