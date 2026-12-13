import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { useGlowRun } from './backend';

vi.mock('./media', async (original) => ({ ...await original<typeof import('./media')>(), useClipData: () => null }));

class Stream {
  static current: Stream;
  onmessage: ((message: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  close = vi.fn();
  addEventListener = vi.fn();
  constructor(readonly url: string) { Stream.current = this; }
  send(event: unknown) { this.onmessage?.({ data: JSON.stringify(event) }); }
}
const follow = { id: 'choir_1', event: { id: 'ev_1', name: 'Festival', stage: 'Stage', night: 'Noaptea 1' }, recorded_at: null, recorded_at_source: null };
const args = { clipId: 'choir_1', beforeSrc: '', clipName: 'phone.mp4', attempt: 0, live: true, follow, kind: 'choir' as const };
const fetchMock = vi.fn<typeof fetch>();
beforeEach(() => {
  vi.stubGlobal('EventSource', Stream);
  vi.stubGlobal('fetch', fetchMock);
  fetchMock.mockImplementation(async (url) => new Response(JSON.stringify(String(url) === '/health' ? { ok: true } : {})));
});
afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

it('follows CHOIR events without requesting missing per-phone SYNC/SENT files', async () => {
  const { result } = renderHook(() => useGlowRun(args));
  await waitFor(() => expect(result.current.mode).toBe('live'));
  expect(Stream.current.url).toBe('/api/runs/choir_1/events');
  act(() => {
    Stream.current.send({ state: 'done', step: 'sync' });
    Stream.current.send({ state: 'done', step: 'sent' });
    Stream.current.send({ state: 'finished', ok: true, problems: [], failed_checks: [] });
  });
  expect(result.current.input).toMatchObject({ sync: null, sent: null });
  expect(result.current.downloadSrc).toBe('/api/clips/choir_1/download');
  expect(result.current.finished).toBe(true);
  expect(fetchMock.mock.calls.map(([url]) => url)).toEqual(['/health']);
});

it('reports CHOIR failures and sends staff back to select phones instead of the solo retry API', async () => {
  const { result } = renderHook(() => useGlowRun(args));
  await waitFor(() => expect(result.current.mode).toBe('live'));
  act(() => Stream.current.send({ state: 'failed', error: 'Not enough usable phones' }));
  expect(result.current).toMatchObject({ error: 'Not enough usable phones', canRetry: false, finished: false });
});

it('shows backend unavailability for a staff run instead of claiming a simulated edit is that run', async () => {
  fetchMock.mockRejectedValue(new TypeError('offline'));
  const { result } = renderHook(() => useGlowRun(args));
  await waitFor(() => expect(result.current.error).toContain('GLOW nu este disponibil'));
  expect(result.current).toMatchObject({ canRetry: false, afterSrc: null, finished: false });
});
