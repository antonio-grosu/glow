import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useGlowRun } from './backend';
import { loadBackup } from './backups';

vi.mock('./backups', () => ({ loadBackup: vi.fn() }));
vi.mock('./media', () => ({
  mediaUrl: (name: string) => `/media/${name}.mp4`,
  useClipData: () => ({ sent: { duration: 10, step: 0.5, bins: [], peaks: [], mix_plan: [] }, edl: { segments: [], overlays: [], metrics: { fan_pov_ratio: 1, duration_s: 10, cuts: 0 } } }),
}));

const options = { clipId: 'fan_01', beforeSrc: '/media/fan_01.mp4', clipName: 'fan.mp4', attempt: 0, live: true };
const backup = { video: '/demo/backup_render.mp4', simulated: true, input: { hook: null } };
let events: FakeEvents;
class FakeEvents {
  onmessage: ((message: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  addEventListener() {}
  close = vi.fn();
  constructor() { events = this; }
}

beforeEach(() => {
  vi.mocked(loadBackup).mockResolvedValue(backup);
  vi.stubGlobal('fetch', vi.fn().mockResolvedValue(Response.json({ ok: false })));
  vi.stubGlobal('EventSource', FakeEvents);
});
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

it('uses a labelled backup with download and no live run id when offline', async () => {
  const { result } = renderHook(() => useGlowRun(options));
  await waitFor(() => expect(result.current.mode).toBe('backup'));
  expect(result.current).toMatchObject({ backupSimulated: true, runId: null, finished: true, downloadSrc: backup.video, simulatedWhy: 'backend indisponibil' });
});

it.each(['crew', 'choir'] as const)('picks the %s backup', async (step) => {
  const { result } = renderHook(() => useGlowRun({ ...options, clipId: step === 'choir' ? 'choir' : 'crew-run', kind: step === 'crew' ? 'crew' : 'solo' }));
  await waitFor(() => expect(result.current.mode).toBe('backup'));
  expect(loadBackup).toHaveBeenCalledWith(step);
});

it('keeps the placeholder and simulated label when no backup exists', async () => {
  vi.mocked(loadBackup).mockResolvedValue(null);
  const { result } = renderHook(() => useGlowRun(options));
  await waitFor(() => expect(result.current.mode).toBe('simulated'));
  expect(result.current.afterSrc).toBe('/media/glow_fan_01.mp4');
});

it('loads a backup for a demo result opened directly', async () => {
  const { result } = renderHook(() => useGlowRun({ ...options, live: false }));
  await waitFor(() => expect(result.current.mode).toBe('backup'));
  expect(fetch).not.toHaveBeenCalled();
});

it.each(['failed', 'lost', 'invalid'] as const)('switches to backup after a %s live run', async (failure) => {
  vi.mocked(fetch).mockResolvedValue(Response.json({ ok: true }));
  const follow = { id: 'existing', event: null, recorded_at: null, recorded_at_source: null };
  const { result } = renderHook(() => useGlowRun({ ...options, follow }));
  await waitFor(() => expect(result.current.mode).toBe('live'));
  act(() => {
    if (failure === 'lost') events.onerror?.();
    else events.onmessage?.({ data: JSON.stringify(failure === 'failed' ? { state: 'failed', error: 'Randare oprită' } : { state: 'finished', ok: false, problems: ['invalid'], failed_checks: [] }) });
  });
  await waitFor(() => expect(result.current.mode).toBe('backup'));
  expect(result.current.error).toBeNull();
  expect(result.current.runId).toBeNull();
  expect(events.close).toHaveBeenCalled();
});
