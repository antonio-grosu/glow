import type { Edl, SentData, SentPeak } from './media';
import type { HookInfo, SyncInfo } from './pipeline';

const SECTION_RO: Record<string, string> = { chorus: 'refren', break: 'pauză' };

export interface BackendSync { status: SyncInfo['status']; confidence: number; artist: string | null; song: string | null; section: string | null; set_time: string | null }
export interface BackendSent { duration: number; step: number; bins: SentData['bins']; peaks: SentPeak[]; mix_plan: { start: number; end: number; near_gain_db: number; reason: string }[] }
export interface BackendHook { hook: object | null; moment?: { t: number; kind: string; strength: number }; caption?: { text: string } }
export interface BackendEdl {
  output: Edl['output'];
  sources: Record<string, { master_offset_s: number }>;
  segments: Omit<Edl['segments'][number], 'at_s' | 'master_in'>[];
  overlays: Edl['overlays'];
  metrics: Edl['metrics'];
}

export const toSyncInfo = (s: BackendSync): SyncInfo => ({
  status: s.status,
  artist: s.artist,
  song: s.song,
  section: s.section && (SECTION_RO[s.section] ?? s.section),
  setTime: s.set_time && s.set_time.replace(/\.\d+$/, ''),
  confidence: s.confidence,
});

export const toSentData = (s: BackendSent, clip: string): SentData => ({
  clip,
  duration: s.duration,
  step: s.step,
  bins: s.bins,
  peaks: s.peaks,
  mix_plan: s.mix_plan.map(({ start, end, near_gain_db, reason }) => (near_gain_db < 0
    ? { start, end, reason, ambient_gain_db: near_gain_db }
    : { start, end, reason, fan_gain_db: near_gain_db })),
});

export const toHookInfo = (h: BackendHook): HookInfo | null => (h.hook && h.moment && h.caption
  ? { caption: h.caption.text, from: h.moment.t, kind: h.moment.kind, strength: h.moment.strength }
  : null);

export function toUiEdl(e: BackendEdl): Edl {
  let at = 0;
  const segments = e.segments.map((s) => {
    const segment = { ...s, at_s: at, master_in: e.sources[s.source].master_offset_s + s.in_s };
    at += (s.out_s - s.in_s) / s.speed;
    return segment;
  });
  return { output: e.output, segments, overlays: e.overlays, metrics: e.metrics };
}
