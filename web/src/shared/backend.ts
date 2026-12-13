/**
 * The GLOW backend (glow/api.py; Vite proxies /api and /health to it): upload the clip, follow the agents live and
 * read their results. When the backend cannot be reached the run is simulated from the placeholder data, and the
 * studio says so.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import { ApiError, failure, getJson } from './api';
import { errorCopy } from './errors';
import { fetchClip, retryClip } from './clips';
import type { CrewEdit } from './crewClips';
import type { FestivalId } from './data';
import { mediaUrl, useClipData } from './media';
import { loadBackup } from './backups';
import { toSyncInfo, toSentData, toHookInfo, toUiEdl, type BackendSync, type BackendSent, type BackendHook, type BackendEdl } from './runData';
import { simulatedInput, type ClipKind, type RunInput } from './pipeline';
import { planFromLine } from './plan';
import { getState } from './store';
import { UploadBroken, uploadFile, type UploadProgress } from './upload';

type BackendEvent =
  | { state: 'started' | 'done'; step: string; line?: string | null }
  | { state: 'finished'; ok: boolean; problems: string[]; failed_checks: string[] }
  | { state: 'failed'; error: string };

export interface RunStart {
  id: string;
  event: { id: string; name: string; stage: string; night: string } | null;
  recorded_at: string | null;
  recorded_at_source: 'fan' | 'file' | null;
}

export interface ClipUpload { clipId: string; file: File; festival: FestivalId; recordedAt: string | null; run: RunStart | null }

export interface GlowRun {
  mode: 'live' | 'simulated' | 'backup' | null;
  backupSimulated?: boolean;
  simulatedWhy: string | null;
  input: RunInput;
  finished: boolean;
  afterSrc: string | null;
  downloadSrc: string | null;
  runId: string | null;
  error: string | null;
  errorCode: string | null;
  /** The server's own words for a failed or unchecked edit (English, may name server paths): console and dev-only "detalii", never the fan's message. */
  errorDetail: string | null;
  canRetry: boolean;
}

const HEARTBEAT_TIMEOUT_MS = 8000;
const CONNECTING: GlowRun = { mode: null, simulatedWhy: null, input: {}, finished: false, afterSrc: null, downloadSrc: null, runId: null, error: null, errorCode: null, errorDetail: null, canRetry: true };

const runFile = (id: string, name: string) => `/api/runs/${id}/files/${name}`;

export async function isBackendReady(): Promise<boolean> {
  const r = await fetch('/health', { signal: AbortSignal.timeout(5000) }).catch(() => null);
  if (!r?.ok) return false;
  const health = await r.json().catch(() => null);
  return health?.ok === true;
}

export function startRun({ file, festival, recordedAt }: Pick<ClipUpload, 'file' | 'festival' | 'recordedAt'>, onProgress: UploadProgress, signal?: AbortSignal): Promise<RunStart> {
  const query = new URLSearchParams({ name: file.name, festival });
  if (recordedAt) query.set('recorded_at', recordedAt);
  return uploadFile<RunStart>(`/api/runs?${query}`, file, onProgress, signal);
}

export async function readClip(src: string, name: string, signal?: AbortSignal): Promise<File> {
  const r = await fetch(src, { signal });
  if (!r.ok) throw await failure(r, src);
  const blob = await r.blob();
  return new File([blob], name, { type: blob.type || 'video/mp4' });
}

/**
 * The run the studio follows: a clip already on the server (sent again on a new attempt if it failed, else followed
 * again; a crew edit whose crew already makes another follows that one), the fan's own upload, or a new upload.
 * Once `signal` is aborted (the fan left the studio) nothing more is sent.
 */
export async function runFor(clipId: string, beforeSrc: string, attempt: number, follow: RunStart | null, signal?: AbortSignal): Promise<RunStart> {
  const stopIfLeft = () => { if (signal?.aborted) throw new DOMException('the studio was left', 'AbortError'); };
  if (follow) {
    if (attempt > 0 && (await fetchClip(follow.id)).status === 'failed') { stopIfLeft(); return retryOrFollow(follow); }
    return follow;
  }
  const upload = getState().upload;
  const own = upload?.clipId === clipId ? upload : null;
  if (own?.run && attempt === 0) return own.run;
  const source = own ?? { file: await readClip(beforeSrc, `${clipId}.mp4`, signal), festival: 'beachplease' as const, recordedAt: null };
  stopIfLeft();
  return startRun(source, () => {}, signal);
}

const RUN_LOST = 'Conexiunea cu GLOW s-a întrerupt.';
const UPLOAD_BROKEN = 'Încărcarea s-a întrerupt. Încearcă din nou.';

/** What the studio says when a run cannot go on: Romanian copy by error code (errors.ts), never the server's English detail. */
export const runErrorCopy = (error: unknown): string => (error instanceof UploadBroken ? UPLOAD_BROKEN : errorCopy(error));

async function retryOrFollow(run: RunStart): Promise<RunStart> {
  try {
    await retryClip(run.id);
    return run;
  } catch (error) {
    if (error instanceof ApiError && error.code === 'crew_run_in_progress' && typeof error.extra.id === 'string') return { ...run, id: error.extra.id };
    throw error;
  }
}

/** Why a crew edit failed: 'cannot_combine' when CREW refused its videos, which would fail the same way again. */
async function crewErrorCode(id: string): Promise<string | null> {
  return ((await fetchClip(id)) as CrewEdit).error_code;
}

/** The server sends a heartbeat every 2 s; silence means the backend is gone even if the connection stays open. */
function followRun(id: string, onEvent: (event: BackendEvent) => void, onLost: () => void): () => void {
  const source = new EventSource(`/api/runs/${id}/events`);
  let watchdog = 0;
  const close = () => { window.clearTimeout(watchdog); source.close(); };
  const lost = () => { close(); onLost(); };
  const alive = () => { window.clearTimeout(watchdog); watchdog = window.setTimeout(lost, HEARTBEAT_TIMEOUT_MS); };
  alive();
  source.addEventListener('heartbeat', alive);
  source.onmessage = (message) => {
    const event = JSON.parse(message.data) as BackendEvent;
    if (event.state === 'finished' || event.state === 'failed') close();
    else alive();
    onEvent(event);
  };
  source.onerror = lost;
  return close;
}

export const EDIT_FAILED = 'Editarea a eșuat. Încearcă din nou.';
export const EDIT_UNCHECKED = 'Montajul nu a trecut verificarea finală, așa că nu ți-l dăm. Încearcă din nou.';

/** The validator's problems or the failed checks, as the server wrote them: the "detalii" of an unchecked edit. */
const whyNotOk = (e: Extract<BackendEvent, { state: 'finished' }>): string => (e.problems.length ? e.problems.join('; ') : e.failed_checks.join(', '));

/**
 * One GLOW run of the clip in the studio. live: follow the backend, on `follow` (a clip already on the server) or on
 * a new upload; otherwise (or when the backend is not ready) a simulated run from the placeholder data. A new attempt
 * starts a new run, or sends the followed clip again. A crew edit's SYNC and SENT stay with each angle until it is
 * finished (RunInput: null), then the soundtrack's are read.
 */
export function useGlowRun({ clipId, beforeSrc, clipName, attempt, live, follow = null, kind = 'solo' }: { clipId: string; beforeSrc: string; clipName: string; attempt: number; live: boolean; follow?: RunStart | null; kind?: ClipKind }): GlowRun {
  const [liveRun, setLiveRun] = useState<GlowRun>(CONNECTING);
  const placeholder = useClipData(liveRun.mode === 'simulated' ? follow ? 'fan_01' : clipId : null);
  // A followed run is the same run whatever its name or "before" say now: a CHOIR run renames its original to the
  // soundtrack phone when it ends, and that must not follow it again from SYNC. Own uploads keep both in the key.
  const latest = useRef({ beforeSrc, clipName });
  latest.current = { beforeSrc, clipName };
  const runKey = follow ? `run:${follow.id}` : `clip:${beforeSrc}\n${clipName}`;

  useEffect(() => {
    const { beforeSrc, clipName } = latest.current;
    let active = true;
    let stop = () => {};
    const leave = new AbortController();
    const update = (p: Partial<GlowRun>) => { if (active) setLiveRun((s) => ({ ...s, ...p })); };
    const found = (p: Partial<RunInput>) => { if (active && !fallingBack) setLiveRun((s) => ({ ...s, input: { ...s.input, ...p } })); };
    let fallingBack = false;
    const fallback = async (reason: string | null, simulateWithoutBackup: boolean) => {
      if (fallingBack) return;
      if (!simulateWithoutBackup && reason) update({ error: reason });   // said at once; a checked backup replaces the run once it has loaded
      fallingBack = true;
      stop();
      const backup = await loadBackup(clipId === 'choir' ? 'choir' : kind);
      if (!active) return;
      if (backup) setLiveRun({ ...CONNECTING, mode: 'backup', input: backup.input, afterSrc: backup.video, downloadSrc: backup.video, finished: true, backupSimulated: backup.simulated, simulatedWhy: reason, canRetry: false });
      else update(simulateWithoutBackup ? { mode: 'simulated', simulatedWhy: reason } : { error: reason });
    };
    const fail = (e: unknown) => { void fallback(runErrorCopy(e), false); };
    setLiveRun(CONNECTING);

    const onEvent = (id: string, e: BackendEvent) => {
      if (fallingBack) return;
      const load = <T,>(file: string, toInput: (json: T) => Partial<RunInput>) => getJson<T>(runFile(id, file)).then((json) => found(toInput(json))).catch(fail);
      const loadSync = () => load<BackendSync>('sync.json', (s) => ({ sync: toSyncInfo(s) }));
      const loadSent = () => load<BackendSent>('sent.json', (s) => ({ sent: toSentData(s, clipName) }));
      const crew = kind === 'crew';
      const choir = kind === 'choir';
      if (e.state === 'failed') {
        console.warn('GLOW run failed:', e.error);
        // staff see CHOIR's own reason (why the phones could not be combined); fans get Romanian copy only (FE-02)
        update({ error: choir ? e.error : EDIT_FAILED, errorDetail: e.error, canRetry: !crew && !choir });
        if (crew) {
          void crewErrorCode(id).then(
            (errorCode) => update({ errorCode, canRetry: errorCode !== 'cannot_combine' }),
            () => update({ errorCode: null, canRetry: false }),
          );
        }
        void fallback(choir ? e.error : EDIT_FAILED, false);
        return;
      }
      if (e.state === 'finished') {
        if (e.ok && crew) { void loadSync(); void loadSent(); }
        if (!e.ok) {
          console.warn('GLOW edit did not pass its checks:', whyNotOk(e));
          update({ canRetry: !follow, errorDetail: whyNotOk(e) });
          void fallback(EDIT_UNCHECKED, false);
          return;
        }
        return update({ finished: true, afterSrc: runFile(id, 'final.mp4'), downloadSrc: `/api/clips/${id}/download` });
      }
      if (e.state === 'started' && e.step === 'plan') found({ plan: null });
      if (e.state === 'done' && e.step === 'event' && e.line) found({ event: e.line });
      if (e.state === 'done' && e.step === 'sync') { if (crew || choir) found({ sync: null }); else void loadSync(); }
      if (e.state === 'done' && e.step === 'sent') { if (crew || choir) found({ sent: null }); else void loadSent(); }
      if (e.state === 'done' && (e.step === 'hook' || e.step === 'plan')) void load<BackendHook>('hook.json', (h) => ({ hook: toHookInfo(h) }));
      if (e.state === 'done' && e.step === 'plan' && e.line) { const plan = planFromLine(e.line); if (plan) found({ plan }); }
      if (e.state === 'started' && e.step === 'render') void load<BackendEdl>('edit.edl.json', (edl) => ({ edl: toUiEdl(edl) }));
    };

    const start = async () => {
      if (!live) return fallback(null, true);
      const ready = await isBackendReady();
      if (!active) return;   // left during the /health check: nothing is uploaded
      if (!ready) {
        if (kind === 'choir' && follow) {
          update({ canRetry: false });
          return fallback('GLOW nu este disponibil. Revino la CHOIR și încearcă din nou.', false);
        }
        return fallback('backend indisponibil', true);
      }
      const run = await runFor(clipId, beforeSrc, attempt, follow, leave.signal);
      if (!active) return;
      update({ mode: 'live', runId: run.id });
      if (run.event) found({ event: run.event.name });
      stop = followRun(run.id, (e) => onEvent(run.id, e), () => { void fallback(RUN_LOST, false); });
    };
    start().catch(fail);
    return () => { active = false; leave.abort(); stop(); };
  }, [clipId, runKey, attempt, live, follow, kind]);

  const simulated = useMemo<GlowRun>(() => {
    if (!placeholder) return { ...CONNECTING, mode: 'simulated' };
    if ('error' in placeholder) return { ...CONNECTING, mode: 'simulated', error: placeholder.error };
    const afterSrc = mediaUrl(clipId === 'choir' ? 'choir' : 'glow_fan_01');
    return { mode: 'simulated', simulatedWhy: null, input: simulatedInput(placeholder.sent, placeholder.edl), finished: true, afterSrc, downloadSrc: null, runId: null, error: null, errorCode: null, errorDetail: null, canRetry: true };
  }, [placeholder, clipId]);

  if (liveRun.mode !== 'simulated') return liveRun;
  return { ...simulated, simulatedWhy: live ? liveRun.simulatedWhy : clipId === 'choir' ? 'CHOIR nu rulează încă în backend' : null };
}
