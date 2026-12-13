import { cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from './api';
import { EDIT_FAILED, EDIT_UNCHECKED, runErrorCopy, useGlowRun, type RunStart } from './backend';
import { UploadBroken } from './upload';

/** The server's answer to POST /api/runs, through a fake XHR (uploads use XHR for progress). */
function answerRuns(status: number, body: object) {
  class FakeXhr {
    upload = { onprogress: null };
    status = 0;
    responseText = '';
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    onabort: (() => void) | null = null;
    open() {}
    setRequestHeader() {}
    abort() {}
    send() { this.status = status; this.responseText = JSON.stringify(body); this.onload?.(); }
  }
  vi.stubGlobal('XMLHttpRequest', FakeXhr);
}

/** /health says the backend is ready and the clip's video loads. */
function backendReady() {
  vi.stubGlobal('fetch', vi.fn<typeof fetch>(async (input) => {
    const url = String(input);
    if (url === '/health') return new Response(JSON.stringify({ ok: true }));
    if (url.endsWith('.json')) return new Promise<Response>(() => {});   // the placeholder data is not needed here
    return new Response(new Blob(['video'], { type: 'video/mp4' }));
  }));
}

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.restoreAllMocks(); });

describe('runErrorCopy', () => {
  it('says each code in Romanian, never the server\'s English detail', () => {
    expect(runErrorCopy(new ApiError(429, 'too_many_in_progress', 'you already have 3 clips in progress'))).toBe('Ai deja 3 clipuri în lucru. Așteaptă să fie gata unul.');
    expect(runErrorCopy(new ApiError(409, 'no_reference', 'the official recording is not ready yet: try again later'))).toBe('Nu avem încă înregistrarea oficială pentru acest moment · încearcă mai târziu');
  });

  it('falls back to a generic Romanian message for an unknown code or any other error', () => {
    expect(runErrorCopy(new ApiError(500, 'something_new', 'boom'))).toBe('Ceva n-a mers. Încearcă din nou.');
    expect(runErrorCopy(new TypeError('Failed to fetch'))).toBe('Ceva n-a mers. Încearcă din nou.');
    expect(runErrorCopy(new UploadBroken())).toBe('Încărcarea s-a întrerupt. Încearcă din nou.');
  });
});

describe('useGlowRun', () => {
  const run = () => renderHook(() => useGlowRun({ clipId: 'fan_01', beforeSrc: '/media/fan_01.mp4', clipName: 'fan_01.mp4', attempt: 1, live: true }));

  it.each([
    [429, 'too_many_in_progress', 'Ai deja 3 clipuri în lucru. Așteaptă să fie gata unul.'],
    [409, 'no_reference', 'Nu avem încă înregistrarea oficială pentru acest moment · încearcă mai târziu'],
    [400, 'brand_new_code', 'Ceva n-a mers. Încearcă din nou.'],
  ])('shows a %i %s from a new attempt in Romanian', async (status, code, copy) => {
    backendReady();
    answerRuns(status, { detail: 'English detail from the server', code });
    const { result } = run();
    await waitFor(() => expect(result.current.error).toBe(copy));
  });
});

/** The run's event stream: sends `events` once the studio listens. */
function streamEvents(events: object[]) {
  class FakeEventSource {
    onmessage: ((m: { data: string }) => void) | null = null;
    onerror: (() => void) | null = null;
    constructor() { setTimeout(() => events.forEach((e) => this.onmessage?.({ data: JSON.stringify(e) })), 0); }
    addEventListener() {}
    close() {}
  }
  vi.stubGlobal('EventSource', FakeEventSource);
}

describe('useGlowRun, a run that ends badly', () => {
  const follow: RunStart = { id: 'r1', event: null, recorded_at: null, recorded_at_source: null };
  const run = () => renderHook(() => useGlowRun({ clipId: 'local-1', beforeSrc: 'blob:x', clipName: 'x.mov', attempt: 0, live: true, follow }));

  it('says a failed edit in Romanian and keeps the server\'s words for "detalii"', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    backendReady();
    streamEvents([{ step: 'sync', state: 'failed', error: 'ValueError: no audio stream' }]);
    const { result } = run();
    await waitFor(() => expect(result.current.error).toBe(EDIT_FAILED));
    expect(result.current.errorDetail).toBe('ValueError: no audio stream');
  });

  it('says an edit that failed its checks in Romanian, with the problems only in "detalii"', async () => {
    vi.spyOn(console, 'warn').mockImplementation(() => {});
    backendReady();
    streamEvents([{ state: 'finished', ok: false, problems: ['fan footage is 40% of the clip, below 60%'], failed_checks: [] }]);
    const { result } = run();
    await waitFor(() => expect(result.current.error).toBe(EDIT_UNCHECKED));
    expect(result.current.errorDetail).toBe('fan footage is 40% of the clip, below 60%');
    expect(result.current.error).not.toMatch(/fan footage/);
  });
});

describe('useGlowRun, a followed run renamed when it ends (CHOIR)', () => {
  it('keeps following the same run: no second stream, the finished run stays finished', async () => {
    backendReady();
    const opened = vi.fn();
    class FakeEventSource {
      onmessage: ((m: { data: string }) => void) | null = null;
      onerror: (() => void) | null = null;
      constructor() {
        opened();
        setTimeout(() => this.onmessage?.({ data: JSON.stringify({ state: 'finished', ok: true, problems: [], failed_checks: [] }) }), 0);
      }
      addEventListener() {}
      close() {}
    }
    vi.stubGlobal('EventSource', FakeEventSource);
    const follow: RunStart = { id: 'choir_1', event: null, recorded_at: null, recorded_at_source: null };
    const { result, rerender } = renderHook((props: { clipName: string; beforeSrc: string }) =>
      useGlowRun({ clipId: 'choir_1', attempt: 0, live: true, follow, kind: 'choir', ...props }), { initialProps: { clipName: '01_aaaa.mp4', beforeSrc: '/api/clips/choir_1/original' } });
    await waitFor(() => expect(result.current.finished).toBe(true));
    rerender({ clipName: '02_bbbb.mp4', beforeSrc: '/api/clips/choir_1/original?v=2' });   // the soundtrack phone is now the original
    await new Promise((resolve) => setTimeout(resolve, 20));
    expect(opened).toHaveBeenCalledTimes(1);
    expect(result.current.finished).toBe(true);
    expect(result.current.afterSrc).toBe('/api/runs/choir_1/files/final.mp4');
  });
});

describe('useGlowRun, leaving the studio', () => {
  /** An upload that never finishes on its own: counts what was sent and aborted. */
  function slowUploads() {
    const xhr = { sent: 0, aborted: 0 };
    class FakeXhr {
      upload = { onprogress: null };
      onload = null;
      onerror = null;
      onabort: (() => void) | null = null;
      open() {}
      setRequestHeader() {}
      send() { xhr.sent++; }
      abort() { xhr.aborted++; this.onabort?.(); }
    }
    vi.stubGlobal('XMLHttpRequest', FakeXhr);
    return xhr;
  }

  /** /health and the clip's video each answer when the test says so. */
  function heldBackend() {
    let health = (_r: Response) => {};
    let video = (_r: Response) => {};
    vi.stubGlobal('fetch', vi.fn<typeof fetch>((input) => {
      const url = String(input);
      if (url === '/health') return new Promise<Response>((resolve) => { health = resolve; });
      if (url.endsWith('.json')) return new Promise<Response>(() => {});
      return new Promise<Response>((resolve) => { video = resolve; });
    }));
    return {
      health: () => health(new Response(JSON.stringify({ ok: true }))),
      video: () => video(new Response(new Blob(['video'], { type: 'video/mp4' }))),
    };
  }

  const retry = () => renderHook(() => useGlowRun({ clipId: 'fan_01', beforeSrc: '/media/fan_01.mp4', clipName: 'fan_01.mp4', attempt: 1, live: true }));
  const settle = () => new Promise((resolve) => setTimeout(resolve, 20));

  it('uploads nothing when the fan leaves during the /health check', async () => {
    const xhr = slowUploads();
    const backend = heldBackend();
    const { unmount } = retry();
    unmount();
    backend.health();
    await settle();
    backend.video();
    await settle();
    expect(xhr.sent).toBe(0);
  });

  it('uploads nothing when the fan leaves while the clip is being read', async () => {
    const xhr = slowUploads();
    const backend = heldBackend();
    const { unmount } = retry();
    backend.health();
    await settle();
    unmount();
    backend.video();
    await settle();
    expect(xhr.sent).toBe(0);
  });

  it('stops the upload when the fan leaves during it', async () => {
    const xhr = slowUploads();
    const backend = heldBackend();
    const { unmount } = retry();
    backend.health();
    await settle();
    backend.video();
    await waitFor(() => expect(xhr.sent).toBe(1));
    unmount();
    expect(xhr.aborted).toBe(1);
  });
});
