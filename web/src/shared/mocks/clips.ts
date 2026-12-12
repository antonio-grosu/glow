/**
 * BE-04 and BE-05 before they exist: GET /api/clips (pages), GET /api/clips/:id and POST /api/runs/:id/retry, kept in
 * memory until the page reloads. The seed has every status. The videos are the placeholder media; following a run live
 * (its events) needs the real backend.
 */
import type { ClipSummary } from '../clips';
import type { MockAnswer, MockRoute } from '.';

const EVENT = { id: 'beachplease-2026-n4-main', name: 'Beach, Please! 2026', stage: 'Main Stage', night: 'Noaptea 4' };
const SYNC = { status: 'ok', artist: 'Yeat', song: 'Talk', section: 'chorus' };

function clip(id: string, media: string, minute: number, extra: Partial<ClipSummary>): ClipSummary {
  const recordedAt = `2026-07-09T21:${String(minute).padStart(2, '0')}:00Z`;
  return {
    id, kind: 'solo', original_name: `${media}.mp4`, festival: 'beachplease', event: EVENT, recorded_at: recordedAt,
    status: 'finished', ok: true, error: null, created_at: recordedAt, finished_at: recordedAt, duration_s: 16.6,
    sync: SYNC, caption: 'POV: ai țipat când a venit drop-ul la Yeat', poster_url: `/media/${media}.jpg`,
    before_url: `/media/${media}.mp4`, after_url: '/media/glow_fan_01.mp4', download_url: '/media/glow_fan_01.mp4', posts: [],
    ...extra,
  };
}

const unfinished = { finished_at: null, duration_s: null, sync: null, caption: null, poster_url: null, after_url: null, download_url: null };
const clips: ClipSummary[] = [
  clip('fan_06_20261212-190000_a1b2c3', 'fan_06', 46, { status: 'processing', ok: null, ...unfinished }),
  clip('fan_05_20261212-185900_d4e5f6', 'fan_05', 45, { status: 'queued', ok: null, ...unfinished }),
  clip('fan_04_20261212-185800_0a1b2c', 'fan_04', 44, { status: 'failed', ok: null, error: 'FFmpegError: the file ended early', ...unfinished }),
  clip('fan_03_20261212-185700_3d4e5f', 'fan_03', 43, { ok: false, after_url: null, download_url: null }),
  clip('fan_02_20261212-185600_6a7b8c', 'fan_02', 42, {}),
  clip('fan_01_20261212-185500_9d0e1f', 'fan_01', 41, { recorded_at: null }),
];

export const mockClips: readonly ClipSummary[] = clips;
export const findMockClip = (id: string) => clips.find((c) => c.id === id);

const notFound = (id: string): MockAnswer => ({ status: 404, body: { detail: `no clip '${id}'`, code: 'not_found' } });

function page(query: URLSearchParams): MockAnswer {
  const limit = Number(query.get('limit') ?? 20);
  const before = query.get('before');
  const start = before ? clips.findIndex((c) => c.id === before) + 1 : 0;
  if (before && start === 0) return { body: { clips: [], next: null } };
  const shown = clips.slice(start, start + limit);
  return { body: { clips: shown, next: start + limit < clips.length ? shown[shown.length - 1].id : null } };
}

function retry(id: string): MockAnswer {
  const found = clips.find((c) => c.id === id);
  if (!found) return { status: 404, body: { detail: `no run '${id}'`, code: 'not_found' } };
  if (found.status !== 'failed') return { status: 409, body: { detail: `run '${id}' did not fail`, code: 'not_failed' } };
  Object.assign(found, { status: 'queued', error: null });
  return { status: 202, body: { id } };
}

export const clipsMocks: MockRoute[] = [
  { method: 'GET', path: '/api/clips', answer: ({ query }) => page(query) },
  { method: 'GET', path: '/api/clips/:id', answer: ({ params }) => { const found = clips.find((c) => c.id === params.id); return found ? { body: found } : notFound(params.id); } },
  { method: 'POST', path: '/api/runs/:id/retry', answer: ({ params }) => retry(params.id) },
];
