/**
 * File uploads with progress (XHR: fetch cannot report upload progress). The answer goes through the same checks as
 * apiFetch (401, `{detail, code}` errors), and with VITE_API_MOCKS=1 a mocked route answers after a simulated upload.
 */
import { checked, mocksOn } from './api';
import { answerFromMocks } from './mocks';

export type UploadProgress = (sent: number, total: number) => void;

export class UploadBroken extends Error {
  constructor() {
    super('the upload was interrupted');
    this.name = 'UploadBroken';
  }
}

const MOCK_STEPS = 12;
const MOCK_STEP_MS = 150;
const NULL_BODY_STATUSES = [204, 205, 304];

const aborted = () => new DOMException('upload aborted', 'AbortError');

function sendWithProgress(url: string, file: File, onProgress: UploadProgress, signal?: AbortSignal): Promise<Response> {
  return new Promise((resolve, reject) => {
    if (signal?.aborted) return reject(aborted());   // left before the upload started: nothing is sent
    const xhr = new XMLHttpRequest();
    xhr.open('POST', url);
    xhr.setRequestHeader('Content-Type', file.type || 'application/octet-stream');
    xhr.upload.onprogress = (e) => onProgress(e.loaded, e.lengthComputable ? e.total : file.size);
    xhr.onload = () => resolve(new Response(NULL_BODY_STATUSES.includes(xhr.status) ? null : xhr.responseText, { status: xhr.status }));
    xhr.onerror = () => reject(new UploadBroken());
    xhr.onabort = () => reject(aborted());
    signal?.addEventListener('abort', () => xhr.abort(), { once: true });
    xhr.send(file);
  });
}

async function mockedUpload(url: string, file: File, onProgress: UploadProgress, signal?: AbortSignal): Promise<Response | null> {
  if (signal?.aborted) throw aborted();
  const answer = await answerFromMocks(url, { method: 'POST', body: file });
  if (!answer?.ok) return answer;
  for (let step = 1; step <= MOCK_STEPS; step++) {
    await new Promise((resolve) => setTimeout(resolve, MOCK_STEP_MS));
    if (signal?.aborted) throw aborted();
    onProgress((file.size * step) / MOCK_STEPS, file.size);
  }
  return answer;
}

export async function uploadFile<T>(url: string, file: File, onProgress: UploadProgress, signal?: AbortSignal): Promise<T> {
  const mocked = mocksOn() ? await mockedUpload(url, file, onProgress, signal) : null;
  const response = await checked(mocked ?? await sendWithProgress(url, file, onProgress, signal), url);
  return response.json();
}
