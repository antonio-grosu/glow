/**
 * Staff events and references from the BE-17 contract, kept in memory until the page reloads. The seed has every
 * reference status. An uploaded reference is processed for a few seconds; a file whose name contains "mut" has no
 * sound (400 needs_audio), and one whose name contains "eroare" fails while processing.
 */
import { FESTIVALS, type FestivalId } from '../data';
import type { EventInput, FestivalEvent, Reference } from '../events';
import type { MockAnswer, MockRoute } from '.';

const PROCESSING_MS = 8000;
const DURATION_S = 3 * 3600;
const AUDIO_EXTENSIONS = ['.wav', '.m4a', '.mp3'];
const ALLOWED_EXTENSIONS = ['.mp4', '.mov', '.m4v', ...AUDIO_EXTENSIONS];

const reference = (status: Reference['status'], startedAt: string, extra: Partial<Reference> = {}): Reference => ({
  id: `ref_${Math.random().toString(36).slice(2, 8)}`, kind: 'video', duration_s: null, recording_started_at: startedAt, status, error: null, processing_s: null, covers: null, ...extra,
});

const ready = (startedAt: string): Reference => reference('ready', startedAt, {
  duration_s: DURATION_S, processing_s: 61, covers: { from: startedAt, to: new Date(Date.parse(startedAt) + DURATION_S * 1000).toISOString() },
});

const events: FestivalEvent[] = [
  { id: 'ev_1', festival: 'beachplease', stage: 'Main Stage', night: 'Noaptea 4', starts_at: '2027-07-10T18:00:00Z', ends_at: '2027-07-11T00:00:00Z',
    sets: [{ artist: 'Yeat', song: 'Talk', ref_start_s: 3600, ref_end_s: 7200 }], reference: ready('2027-07-10T18:00:00Z') },
  { id: 'ev_2', festival: 'beachplease', stage: 'Beach Stage', night: 'Noaptea 4', starts_at: '2027-07-10T19:00:00Z', ends_at: '2027-07-11T01:00:00Z',
    sets: [], reference: reference('processing', '2027-07-10T19:00:00Z') },
  { id: 'ev_3', festival: 'beachplease', stage: 'Main Stage', night: 'Noaptea 3', starts_at: '2027-07-09T18:00:00Z', ends_at: '2027-07-10T00:00:00Z',
    sets: [], reference: reference('uploading', '2027-07-09T18:00:00Z') },
  { id: 'ev_4', festival: 'beachplease', stage: 'Main Stage', night: 'Noaptea 5', starts_at: '2027-07-11T18:00:00Z', ends_at: '2027-07-12T00:00:00Z',
    sets: [], reference: reference('failed', '2027-07-11T18:00:00Z', { error: 'needs_audio' }) },
  { id: 'ev_5', festival: 'beachplease', stage: 'Beach Stage', night: 'Noaptea 5', starts_at: '2027-07-11T19:00:00Z', ends_at: '2027-07-12T01:00:00Z',
    sets: [], reference: null },
  { id: 'ev_6', festival: 'galaxia', stage: 'Main Stage', night: 'Noaptea 1', starts_at: '2027-07-15T17:00:00Z', ends_at: '2027-07-15T23:00:00Z',
    sets: [], reference: ready('2027-07-15T17:00:00Z') },
];
export const mockEvent = (id: string) => events.find((event) => event.id === id);

const processingSince = new Map<string, { at: number; fails: boolean }>();
let nextId = events.length + 1;

function withProgress(event: FestivalEvent): FestivalEvent {
  const job = event.reference && processingSince.get(event.reference.id);
  if (!job || !event.reference || Date.now() - job.at < PROCESSING_MS) return event;
  processingSince.delete(event.reference.id);
  event.reference = job.fails
    ? { ...event.reference, status: 'failed', error: 'needs_audio' }
    : { ...ready(event.reference.recording_started_at), id: event.reference.id, kind: event.reference.kind, processing_s: Math.round(PROCESSING_MS / 1000) };
  return event;
}

const error = (status: number, code: string, detail: string): MockAnswer => ({ status, body: { detail, code } });
const overlaps = (a: EventInput, b: FestivalEvent) => a.festival === b.festival && a.stage.toLowerCase() === b.stage.toLowerCase() && a.starts_at < b.ends_at && b.starts_at < a.ends_at;

function invalid(input: EventInput, id?: string): MockAnswer | null {
  if (!FESTIVALS.some((f) => f.id === input.festival)) return error(400, 'unknown_festival', `no festival '${input.festival}'`);
  if (!input.stage || !input.night || !(input.ends_at > input.starts_at)) return error(400, 'bad_event', 'stage, night and a start before the end are required');
  if (events.some((e) => e.id !== id && overlaps(input, e))) return error(409, 'event_overlap', 'another event on this stage overlaps');
  return null;
}

function upload(eventId: string, query: URLSearchParams): MockAnswer {
  const event = events.find((e) => e.id === eventId);
  if (!event) return error(404, 'not_found', `no event '${eventId}'`);
  const name = (query.get('name') ?? '').toLowerCase();
  if (!ALLOWED_EXTENSIONS.some((ext) => name.endsWith(ext))) return error(400, 'bad_type', `GLOW takes ${ALLOWED_EXTENSIONS.join(', ')} references, not '${name}'`);
  if (name.includes('mut')) return error(400, 'needs_audio', 'the reference has no sound');
  const startedAt = query.get('recording_started_at') ?? event.starts_at;
  event.reference = reference('processing', startedAt, { kind: AUDIO_EXTENSIONS.some((ext) => name.endsWith(ext)) ? 'audio' : 'video' });
  processingSince.set(event.reference.id, { at: Date.now(), fails: name.includes('eroare') });
  return { status: 202, body: { reference: event.reference } };
}

export const eventsMocks: MockRoute[] = [
  { method: 'GET', path: '/api/staff/events', answer: ({ query }) => ({ body: { events: events.filter((e) => e.festival === (query.get('festival') as FestivalId)).map(withProgress) } }) },
  {
    method: 'POST',
    path: '/api/staff/events',
    answer: ({ body }) => {
      const input = body as EventInput;
      const problem = invalid(input);
      if (problem) return problem;
      const event: FestivalEvent = { ...input, id: `ev_${nextId++}`, reference: null };
      events.push(event);
      return { status: 201, body: event };
    },
  },
  {
    method: 'PATCH',
    path: '/api/staff/events/:id',
    answer: ({ params, body }) => {
      const event = events.find((e) => e.id === params.id);
      if (!event) return error(404, 'not_found', `no event '${params.id}'`);
      const input = body as EventInput;
      const problem = invalid(input, event.id);
      if (problem) return problem;
      Object.assign(event, input);
      return { body: event };
    },
  },
  { method: 'POST', path: '/api/staff/events/:id/reference', answer: ({ params, query }) => upload(params.id, query) },
];
