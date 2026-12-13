/**
 * The GLOW backend (glow/api.py; Vite proxies /api and /health to it): upload the clip, follow the agents live and
 * read their results. When the backend cannot be reached the run is simulated from the placeholder data, and the
 * studio says so.
 */
import { useEffect, useMemo, useState } from 'react';
import { ApiError, failure, getJson } from './api';
import { fetchClip, retryClip } from './clips';
import type { CrewEdit } from './crewClips';
import type { FestivalId } from './data';
import { mediaUrl, useClipData, type Edl, type SentData, type SentPeak } from './media';
import { simulatedInput, type ClipKind, type HookInfo, type RunInput, type SyncInfo } from './pipeline';
import { planFromLine } from './plan';
import { getState } from './store';
import { uploadFile, type UploadProgress } from './upload';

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
  errorCode: string | null;
  canRetry: boolean;
}

const HEARTBEAT_TIMEOUT_MS = 8000;
const SECTION_RO: Record<string, string> = { chorus: 'refren', break: 'pauză' };
const CONNECTING: GlowRun = { mode: null, simulatedWhy: null, input: {}, finished: false, afterSrc: null, downloadSrc: null, runId: null, error: null, errorCode: null, canRetry: true };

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

export async function readClip(src: string, name: string): Promise<File> {
  const r = await fetch(src);
  if (!r.ok) throw await failure(r, src);
  const blob = await r.blob();
  return new File([blob], name, { type: blob.type || 'video/mp4' });
}

/**
 * The run the studio follows: a clip already on the server (sent again on a new attempt if it failed, else followed
 * again; a crew edit whose crew already makes another follows that one), the fan's own upload, or a new upload.
 */
export async function runFor(clipId: string, beforeSrc: string, attempt: number, follow: RunStart | null): Promise<RunStart> {
  if (follow) {
    if (attempt > 0 && (await fetchClip(follow.id)).status === 'failed') return retryOrFollow(follow);
    return follow;
  }
  const upload = getState().upload;
  const own = upload?.clipId === clipId ? upload : null;
  if (own?.run && attempt === 0) return own.run;
  const source = own ?? { file: await readClip(beforeSrc, `${clipId}.mp4`), festival: 'beachplease' as const, recordedAt: null };
  return startRun(source, () => {});
}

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

function whyNotOk(e: Extract<BackendEvent, { state: 'finished' }>): string {
  if (e.problems.length) return `Lista de montaj nu respectă regulile: ${e.problems.join('; ')}`;
  return `Clipul nu a trecut verificările: ${e.failed_checks.join(', ')}`;
}

/**
 * One GLOW run of the clip in the studio. live: follow the backend, on `follow` (a clip already on the server) or on
 * a new upload; otherwise (or when the backend is not ready) a simulated run from the placeholder data. A new attempt
 * starts a new run, or sends the followed clip again. A crew edit's SYNC and SENT stay with each angle until it is
 * finished (RunInput: null), then the soundtrack's are read. HOOK's result is read again after GLOW's plan, which
 * rewrites it when Claude changes the opening or the caption.
 */
export function useGlowRun({ clipId, beforeSrc, clipName, attempt, live, follow = null, kind = 'solo' }: { clipId: string; beforeSrc: string; clipName: string; attempt: number; live: boolean; follow?: RunStart | null; kind?: ClipKind }): GlowRun {
  const placeholder = useClipData(follow ? null : clipId);
  const [liveRun, setLiveRun] = useState<GlowRun>(CONNECTING);

  useEffect(() => {
    if (!live) return;
    let active = true;
    let stop = () => {};
    const update = (p: Partial<GlowRun>) => { if (active) setLiveRun((s) => ({ ...s, ...p })); };
    const found = (p: Partial<RunInput>) => { if (active) setLiveRun((s) => ({ ...s, input: { ...s.input, ...p } })); };
    const fail = (e: unknown) => update({ error: e instanceof Error ? e.message : String(e) });
    setLiveRun(CONNECTING);

    const onEvent = (id: string, e: BackendEvent) => {
      const load = <T,>(file: string, toInput: (json: T) => Partial<RunInput>) => getJson<T>(runFile(id, file)).then((json) => found(toInput(json))).catch(fail);
      const loadSync = () => load<BackendSync>('sync.json', (s) => ({ sync: toSyncInfo(s) }));
      const loadSent = () => load<BackendSent>('sent.json', (s) => ({ sent: toSentData(s, clipName) }));
      const crew = kind === 'crew';
      const choir = kind === 'choir';
      if (e.state === 'failed') {
        update({ error: e.error, canRetry: !crew && !choir });
        if (crew) {
          void crewErrorCode(id).then(
            (errorCode) => update({ errorCode, canRetry: errorCode !== 'cannot_combine' }),
            () => update({ errorCode: null, canRetry: false }),
          );
        }
        return;
      }
      if (e.state === 'finished') {
        if (e.ok && crew) { void loadSync(); void loadSent(); }
        return update(e.ok ? { finished: true, afterSrc: runFile(id, 'final.mp4'), downloadSrc: `/api/clips/${id}/download` } : { error: whyNotOk(e), canRetry: !follow });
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
      if (!(await isBackendReady())) {
        if (kind === 'choir' && follow) return update({ error: 'GLOW nu este disponibil. Revino la CHOIR și încearcă din nou.', canRetry: false });
        return update({ mode: 'simulated', simulatedWhy: 'backend indisponibil' });
      }
      const run = await runFor(clipId, beforeSrc, attempt, follow);
      if (!active) return;
      update({ mode: 'live', runId: run.id });
      if (run.event) found({ event: run.event.name });
      stop = followRun(run.id, (e) => onEvent(run.id, e), () => fail(new Error('Conexiunea cu GLOW s-a întrerupt.')));
    };
    start().catch(fail);
    return () => { active = false; stop(); };
  }, [clipId, beforeSrc, clipName, attempt, live, follow, kind]);

  const simulated = useMemo<GlowRun>(() => {
    if (!placeholder) return { ...CONNECTING, mode: 'simulated' };
    const afterSrc = mediaUrl(clipId === 'choir' ? 'choir' : 'glow_fan_01');
    return { mode: 'simulated', simulatedWhy: null, input: simulatedInput(placeholder.sent, placeholder.edl), finished: true, afterSrc, downloadSrc: null, runId: null, error: null, errorCode: null, canRetry: true };
  }, [placeholder, clipId]);

  if (live && liveRun.mode !== 'simulated') return liveRun;
  return { ...simulated, simulatedWhy: live ? liveRun.simulatedWhy : clipId === 'choir' ? 'CHOIR nu rulează încă în backend' : null };
}
