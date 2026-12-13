/** Placeholder media produced by tools/footage/make_media.py (synthetic concert). */
import { useEffect, useState } from 'react';

export const mediaUrl = (name: string, ext = 'mp4') => `/media/${name}.${ext}`;
export const posterUrl = (name: string) => `/media/${name}.jpg`;

export interface SentBin { t: number; energy: number; scream: number; singing: number; speech: number; cheering: number }
export interface SentPeak { type: 'scream' | 'singing' | 'cheering'; t: number; end: number; strength: number }
export interface SentData { clip: string; duration: number; step: number; bins: SentBin[]; peaks: SentPeak[]; mix_plan: { start: number; end: number; ambient_gain_db?: number; fan_gain_db?: number; reason: string }[] }
export interface EdlSegment { source: string; in_s: number; out_s: number; at_s: number; master_in: number; speed: number; reason: string; audio: Record<string, unknown> }
export interface Edl { output: { width: number; height: number; fps: number }; segments: EdlSegment[]; overlays: { type: string; text?: string; start_s: number; end_s: number }[]; metrics: { fan_pov_ratio: number; duration_s: number; cuts: number } }

const cache = new Map<string, Promise<unknown>>();
export function loadJson<T>(path: string): Promise<T> {
  if (!cache.has(path)) cache.set(path, fetch(path).then((r) => {
    if (!r.ok) throw new Error('Fișierele demonstrației nu sunt disponibile.');
    return r.json();
  }).catch((error) => { cache.delete(path); throw error; }));
  return cache.get(path) as Promise<T>;
}

/** SENT + EDL for a demo clip (null: none, e.g. a clip on the server). Every demo clip reuses fan_01's edit data (only fan_01 has a rendered GLOW version). */
export function useClipData(clipId: string | null) {
  const [data, setData] = useState<{ sent: SentData; edl: Edl } | { error: string } | null>(null);
  useEffect(() => {
    setData(null);
    if (clipId === null) return;
    let alive = true;
    const sentId = clipId.startsWith('fan_') ? clipId : 'fan_01';
    Promise.all([loadJson<SentData>(`/media/${sentId}.sent.json`), loadJson<Edl>('/media/glow_fan_01.edl.json')]).then(
      ([sent, edl]) => { if (alive) setData({ sent, edl }); },
      () => { if (alive) setData({ error: 'Fișierele demonstrației nu sunt disponibile.' }); },
    );
    return () => { alive = false; };
  }, [clipId]);
  return data;
}
