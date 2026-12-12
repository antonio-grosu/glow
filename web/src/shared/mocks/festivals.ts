/**
 * BE-03 before it exists: GET /api/festivals, and the checks POST /api/runs makes before storing a clip. Beach, Please!
 * has one ready event (Main Stage · Noaptea 4); Galaxia's reference is still processing; the others have none. A valid
 * upload is passed on to the real backend, so the run itself is real.
 */
import { FESTIVALS } from '../data';
import type { FestivalEventSummary, FestivalOption } from '../festivals';
import type { MockAnswer, MockRoute } from '.';

const EVENTS: Partial<Record<string, FestivalEventSummary[]>> = {
  beachplease: [
    { id: 'ev_1', name: 'Beach, Please! · Main Stage · Noaptea 4', stage: 'Main Stage', night: 'Noaptea 4', starts_at: '2026-07-10T18:00:00Z', ends_at: '2026-07-11T00:00:00Z', reference: 'ready' },
    { id: 'ev_2', name: 'Beach, Please! · Beach Stage · Noaptea 4', stage: 'Beach Stage', night: 'Noaptea 4', starts_at: '2026-07-10T19:00:00Z', ends_at: '2026-07-11T01:00:00Z', reference: 'processing' },
  ],
  galaxia: [
    { id: 'ev_6', name: 'Galaxia · Main Stage · Noaptea 1', stage: 'Main Stage', night: 'Noaptea 1', starts_at: '2026-07-15T17:00:00Z', ends_at: '2026-07-15T23:00:00Z', reference: 'processing' },
  ],
};
const MARGIN_MS = 3600 * 1000;

const festivals = (): FestivalOption[] => FESTIVALS.map((f) => ({ id: f.id, name: f.name, family: f.family, events: EVENTS[f.id] ?? [] }));
const error = (status: number, code: string, detail: string): MockAnswer => ({ status, body: { detail, code } });

function checkRun(query: URLSearchParams): MockAnswer | null {
  const festival = festivals().find((f) => f.id === query.get('festival'));
  if (!festival) return error(400, 'unknown_festival', `festival must be one of ${FESTIVALS.map((f) => f.id).join(', ')}`);
  const recordedAt = query.get('recorded_at');
  const at = recordedAt ? Date.parse(recordedAt) : null;
  if (at !== null && (Number.isNaN(at) || at > Date.now() || at < Date.UTC(2020, 0, 1))) return error(400, 'bad_recorded_at', 'recorded_at must be an ISO time between 2020 and now');
  const ready = (festival.events ?? []).filter((e) => e.reference === 'ready');
  const covered = at === null ? ready.length > 0 : ready.some((e) => Date.parse(e.starts_at) - MARGIN_MS <= at && at <= Date.parse(e.ends_at) + MARGIN_MS);
  return covered ? null : error(409, 'no_reference', 'no ready reference recording for this festival and time');
}

export const festivalsMocks: MockRoute[] = [
  { method: 'GET', path: '/api/festivals', answer: () => ({ body: { festivals: festivals() } }) },
  { method: 'POST', path: '/api/runs', answer: ({ query }) => checkRun(query) },
];
