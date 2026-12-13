/**
 * The GLOW backend (glow/api.py; Vite proxies /api and /health to it): upload the clip, follow the agents live and
 * read their results. When the backend cannot be reached the run is simulated from the placeholder data, and the
 * studio says so.
 */
import { useEffect, useMemo, useState } from 'react';
import { failure, getJson } from './api';
import { errorCopy } from './errors';
import { fetchClip, retryClip } from './clips';
import type { FestivalId } from './data';
import { mediaUrl, useClipData, type Edl, type SentData, type SentPeak } from './media';
import { simulatedInput, type HookInfo, type RunInput, type SyncInfo } from './pipeline';
import { getState } from './store';
import { UploadBroken, uploadFile, type UploadProgress } from './upload';

type BackendEvent =
  | { state: 'started' | 'done'; step: string; line?: string | null }
  | { state: 'finished'; ok: boolean; problems: string[]; failed_checks: string[] }
  | { state: 'failed'; error: string };

interface BackendSync { status: SyncInfo['status']; confidence: number; artist: string | null; song: string | null; section: string | null; set_time: string | null }
interface BackendSent { duration: number; step: number; bins: SentData['bins']; peaks: SentPeak[]; mix_plan: { start: number; end: number; near_gain_db: number; reason: string }[] }
interface BackendHook { hook: object | null; moment?: { t: number; kind: string; strength: number }; caption?: { text: string } }
interface BackendEdl {
  output: Edl['output'];
  sources: Record<string, { master_offset_s: number }>;
  segments: Omit<Edl['segments'][number], 'at_s' | 'master_in'>[];
  overlays: Edl['overlays'];
  metrics: Edl['metrics'];
}

export interface RunStart {
  id: string;
  event: { id: string; name: string; stage: string; night: string } | null;
  recorded_at: string | null;
  recorded_at_source: 'fan' | 'file' | null;
}

export interface ClipUpload { clipId: string; file: File; festival: FestivalId; recordedAt: string | null; run: RunStart | null }

export interface GlowRun {
  mode: 'live' | 'simulated' | null;
  simulatedWhy: string | null;
  input: RunInput;
  finished: boolean;
  afterSrc: string | null;
  downloadSrc: string | null;
  runId: string | null;
  error: string | null;
  /** The server's own words for a failed or unchecked edit (English, may name server paths): console and dev-only "detalii", never the fan's message. */
  errorDetail: string | null;
  canRetry: boolean;
}

const HEARTBEAT_TIMEOUT_MS = 8000;
const SECTION_RO: Record<string, string> = { chorus: 'refren', break: 'pauză' };
const CONNECTING: GlowRun = { mode: null, simulatedWhy: null, input: {}, finished: false, afterSrc: null, downloadSrc: null, runId: null, error: null, errorDetail: null, canRetry: true };

const runFile = (id: string, name: string) => `/api/runs/${id}/files/${name}`;

export async function isBackendReady(): Promise<boolean> {
  const r = await fetch('/health').catch(() => null);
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
 * again), the fan's own upload, or a new upload. Once `signal` is aborted (the fan left the studio) nothing more is sent.
 */
export async function runFor(clipId: string, beforeSrc: string, attempt: number, follow: RunStart | null, signal?: AbortSignal): Promise<RunStart> {
  const stopIfLeft = () => { if (signal?.aborted) throw new DOMException('the studio was left', 'AbortError'); };
  if (follow) {
    if (attempt > 0 && (await fetchClip(follow.id)).status === 'failed') { stopIfLeft(); await retryClip(follow.id); }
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

const toSyncInfo = (s: BackendSync): SyncInfo => ({
  status: s.status,
  artist: s.artist,
  song: s.song,
  section: s.section && (SECTION_RO[s.section] ?? s.section),
  setTime: s.set_time && s.set_time.replace(/\.\d+$/, ''),
  confidence: s.confidence,
});

const toSentData = (s: BackendSent, clip: string): SentData => ({
  clip,
  duration: s.duration,
  step: s.step,
  bins: s.bins,
  peaks: s.peaks,
  mix_plan: s.mix_plan.map(({ start, end, near_gain_db, reason }) => (near_gain_db < 0
    ? { start, end, reason, ambient_gain_db: near_gain_db }
    : { start, end, reason, fan_gain_db: near_gain_db })),
});

const toHookInfo = (h: BackendHook): HookInfo | null => (h.hook && h.moment && h.caption
  ? { caption: h.caption.text, from: h.moment.t, kind: h.moment.kind, strength: h.moment.strength }
  : null);

function toUiEdl(e: BackendEdl): Edl {
  let at = 0;
  const segments = e.segments.map((s) => {
    const segment = { ...s, at_s: at, master_in: e.sources[s.source].master_offset_s + s.in_s };
    at += (s.out_s - s.in_s) / s.speed;
    return segment;
  });
  return { output: e.output, segments, overlays: e.overlays, metrics: e.metrics };
}

export const EDIT_FAILED = 'Editarea a eșuat. Încearcă din nou.';
export const EDIT_UNCHECKED = 'Montajul nu a trecut verificarea finală, așa că nu ți-l dăm. Încearcă din nou.';

/** The validator's problems or the failed checks, as the server wrote them: the "detalii" of an unchecked edit. */
const whyNotOk = (e: Extract<BackendEvent, { state: 'finished' }>): string => (e.problems.length ? e.problems.join('; ') : e.failed_checks.join(', '));

/**
 * One GLOW run of the clip in the studio. live: follow the backend, on `follow` (a clip already on the server) or on
 * a new upload; otherwise (or when the backend is not ready) a simulated run from the placeholder data. A new attempt
 * starts a new run, or sends the followed clip again.
 */
export function useGlowRun({ clipId, beforeSrc, clipName, attempt, live, follow = null }: { clipId: string; beforeSrc: string; clipName: string; attempt: number; live: boolean; follow?: RunStart | null }): GlowRun {
  const placeholder = useClipData(follow ? null : clipId);
  const [liveRun, setLiveRun] = useState<GlowRun>(CONNECTING);

  useEffect(() => {
    if (!live) return;
    let active = true;
    let stop = () => {};
    const leave = new AbortController();
    const update = (p: Partial<GlowRun>) => { if (active) setLiveRun((s) => ({ ...s, ...p })); };
    const found = (p: Partial<RunInput>) => { if (active) setLiveRun((s) => ({ ...s, input: { ...s.input, ...p } })); };
    const fail = (e: unknown) => update({ error: runErrorCopy(e) });
    setLiveRun(CONNECTING);

    const onEvent = (id: string, e: BackendEvent) => {
      if (e.state === 'failed') { console.warn('GLOW run failed:', e.error); return update({ error: EDIT_FAILED, errorDetail: e.error }); }
      if (e.state === 'finished' && !e.ok) { console.warn('GLOW edit did not pass its checks:', whyNotOk(e)); return update({ error: EDIT_UNCHECKED, errorDetail: whyNotOk(e), canRetry: !follow }); }
      if (e.state === 'finished') return update({ finished: true, afterSrc: runFile(id, 'final.mp4'), downloadSrc: `/api/clips/${id}/download` });
      const load = <T,>(file: string, toInput: (json: T) => Partial<RunInput>) => getJson<T>(runFile(id, file)).then((json) => found(toInput(json))).catch(fail);
      if (e.state === 'done' && e.step === 'event' && e.line) found({ event: e.line });
      if (e.state === 'done' && e.step === 'sync') void load<BackendSync>('sync.json', (s) => ({ sync: toSyncInfo(s) }));
      if (e.state === 'done' && e.step === 'sent') void load<BackendSent>('sent.json', (s) => ({ sent: toSentData(s, clipName) }));
      if (e.state === 'done' && e.step === 'hook') void load<BackendHook>('hook.json', (h) => ({ hook: toHookInfo(h) }));
      if (e.state === 'started' && e.step === 'render') void load<BackendEdl>('edit.edl.json', (edl) => ({ edl: toUiEdl(edl) }));
    };

    const start = async () => {
      const ready = await isBackendReady();
      if (!active) return;   // left during the /health check: nothing is uploaded
      if (!ready) return update({ mode: 'simulated', simulatedWhy: 'backend indisponibil' });
      const run = await runFor(clipId, beforeSrc, attempt, follow, leave.signal);
      if (!active) return;
      update({ mode: 'live', runId: run.id });
      if (run.event) found({ event: run.event.name });
      stop = followRun(run.id, (e) => onEvent(run.id, e), () => update({ error: RUN_LOST }));
    };
    start().catch(fail);
    return () => { active = false; leave.abort(); stop(); };
  }, [clipId, beforeSrc, clipName, attempt, live, follow]);

  const simulated = useMemo<GlowRun>(() => {
    if (!placeholder) return { ...CONNECTING, mode: 'simulated' };
    const afterSrc = mediaUrl(clipId === 'choir' ? 'choir' : 'glow_fan_01');
    return { mode: 'simulated', simulatedWhy: null, input: simulatedInput(placeholder.sent, placeholder.edl), finished: true, afterSrc, downloadSrc: null, runId: null, error: null, errorDetail: null, canRetry: true };
  }, [placeholder, clipId]);

  if (live && liveRun.mode !== 'simulated') return liveRun;
  return { ...simulated, simulatedWhy: live ? liveRun.simulatedWhy : clipId === 'choir' ? 'CHOIR nu rulează încă în backend' : null };
}
