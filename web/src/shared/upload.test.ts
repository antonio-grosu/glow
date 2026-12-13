import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from './api';
import { UploadBroken, uploadFile } from './upload';

type Outcome = { status: number; body: string } | 'network-error';

function fakeXhr(outcome: Outcome) {
  const sent: { url?: string; type?: string; file?: unknown } = {};
  class FakeXhr {
    upload: { onprogress: ((e: ProgressEvent) => void) | null } = { onprogress: null };
    status = 0;
    responseText = '';
    onload: (() => void) | null = null;
    onerror: (() => void) | null = null;
    onabort: (() => void) | null = null;
    open(_method: string, url: string) { sent.url = url; }
    setRequestHeader(_name: string, value: string) { sent.type = value; }
    abort() { this.onabort?.(); }
    send(file: File) {
      sent.file = file;
      this.upload.onprogress?.({ loaded: file.size / 2, total: file.size, lengthComputable: true } as ProgressEvent);
      if (outcome === 'network-error') return this.onerror?.();
      this.status = outcome.status;
      this.responseText = outcome.body;
      this.onload?.();
    }
  }
  vi.stubGlobal('XMLHttpRequest', FakeXhr);
  return sent;
}

const file = new File(['x'.repeat(100)], 'set.mp4', { type: 'video/mp4' });

afterEach(() => vi.unstubAllGlobals());

describe('uploadFile', () => {
  it('sends the file, reports progress and returns the answer', async () => {
    const sent = fakeXhr({ status: 202, body: JSON.stringify({ reference: { id: 'r1' } }) });
    const progress = vi.fn();
    expect(await uploadFile('/api/staff/events/ev_1/reference?name=set.mp4', file, progress)).toEqual({ reference: { id: 'r1' } });
    expect(sent).toEqual({ url: '/api/staff/events/ev_1/reference?name=set.mp4', type: 'video/mp4', file });
    expect(progress).toHaveBeenCalledWith(50, 100);
  });

  it('turns an error answer into an ApiError', async () => {
    fakeXhr({ status: 400, body: JSON.stringify({ detail: 'no sound', code: 'needs_audio' }) });
    const error = await uploadFile('/api/x', file, vi.fn()).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect(error).toMatchObject({ status: 400, code: 'needs_audio' });
  });

  it('sends nothing when the signal was aborted before the upload started', async () => {
    const sent = fakeXhr({ status: 201, body: '{}' });
    const controller = new AbortController();
    controller.abort();
    const progress = vi.fn();
    await expect(uploadFile('/api/runs?name=set.mp4', file, progress, controller.signal)).rejects.toMatchObject({ name: 'AbortError' });
    expect(sent).toEqual({});
    expect(progress).not.toHaveBeenCalled();
  });

  it('reports a broken connection as UploadBroken', async () => {
    fakeXhr('network-error');
    await expect(uploadFile('/api/x', file, vi.fn())).rejects.toBeInstanceOf(UploadBroken);
  });
});
