import { cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from './api';
import { runErrorCopy, useGlowRun } from './backend';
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

afterEach(() => { cleanup(); vi.unstubAllGlobals(); });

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
