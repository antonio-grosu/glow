/**
 * Simulated GLOW run for the UI prototypes. It does not process video: it replays the agents'
 * work as a timed script built from the real placeholder data (SENT timeline + EDL json),
 * so every concept shows the same, believable sequence: SYNC -> SENT -> POW -> HOOK -> render.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import type { AgentId } from './data';
import { SET } from './data';
import type { Edl, SentData } from './media';
import { fmtT } from './format';

export type RunKind = 'start' | 'log' | 'result' | 'done';
export interface RunEvent {
  at: number;            // seconds after the run starts (at speed 1)
  agent: AgentId;
  kind: RunKind;
  text: string;
  /** structured payload for visualisations */
  data?: Record<string, unknown>;
}

export interface RunScript {
  events: RunEvent[];
  windows: Record<'glow' | 'sync' | 'sent' | 'pow' | 'hook' | 'render', [number, number]>;
  total: number;
  results: {
    sync: { artist: string; song: string; section: string; setTime: string; confidence: number; offset: string };
    sent: { peaks: SentData['peaks']; ducked: number; topPeak: SentData['peaks'][number] | undefined };
    pow: { cuts: number; fanPov: number; officials: string[] };
    hook: { caption: string; from: number };
  };
}

const W = { glow: [0, 1.3], sync: [1.3, 5.9], sent: [5.9, 11.0], pow: [11.0, 15.4], hook: [15.4, 18.8], render: [18.8, 23.4] } as const;

export function buildRun(sent: SentData, edl: Edl, clipDuration: number): RunScript {
  const ev: RunEvent[] = [];
  const add = (at: number, agent: AgentId, kind: RunKind, text: string, data?: Record<string, unknown>) => ev.push({ at, agent, kind, text, data });
  const caption = edl.overlays.find((o) => o.type === 'text')?.text ?? '';
  const peaks = sent.peaks;
  const top = [...peaks].filter((p) => p.type === 'scream').sort((a, b) => b.strength - a.strength)[0];

  add(0.0, 'glow', 'start', `Am primit clipul · ${clipDuration.toFixed(1)} s · vertical · 30 fps`);
  add(0.6, 'glow', 'log', 'Trimit clipul la agenți: SYNC → SENT → POW → HOOK');

  add(W.sync[0], 'sync', 'start', 'Ascult clipul și caut momentul în concert');
  add(W.sync[0] + 0.7, 'sync', 'log', 'Ora din telefon: 10 iulie 2027, 00:41:07');
  add(W.sync[0] + 1.5, 'sync', 'log', `Program ${SET.stage}: ${SET.artist}, ${SET.setStart}–01:30`);
  add(W.sync[0] + 2.4, 'sync', 'log', 'Corelez sunetul cu mixul oficial al scenei…', { correlating: true });
  add(W.sync[0] + 3.7, 'sync', 'log', `Potrivire găsită: ${SET.clipAt} în setul ${SET.artist}`);
  add(W.sync[1] - 0.3, 'sync', 'result', `${SET.artist} · «${SET.song}» · build-up → drop → refren`, { confidence: 0.94 });

  add(W.sent[0], 'sent', 'start', 'Ascult emoția: țipete, refren cântat, energie');
  const span = W.sent[1] - W.sent[0] - 1.2;
  peaks.forEach((p, i) => {
    const at = W.sent[0] + 0.8 + (span * (p.t / Math.max(1, sent.duration)));
    const label = p.type === 'scream' ? `Țipăt la ${fmtT(p.t)} · ${Math.round(p.strength * 100)}%` : `Refren cântat ${fmtT(p.t)}–${fmtT(p.end)}`;
    add(at, 'sent', 'log', label, { peak: i });
  });
  sent.mix_plan.filter((m) => m.ambient_gain_db).forEach((m) => add(W.sent[0] + 1.4, 'sent', 'log', `Vorbă în apropiere ${fmtT(m.start)}–${fmtT(m.end)} → ${m.ambient_gain_db} dB`));
  add(W.sent[1] - 0.3, 'sent', 'result', `${peaks.length} momente de emoție · nimic adăugat, doar mixat`);

  add(W.pow[0], 'pow', 'start', 'Aleg unghiurile: tu rămâi vedeta, camerele oficiale arată scara');
  const segs = edl.segments;
  segs.forEach((s, i) => {
    const at = W.pow[0] + 0.5 + (i / segs.length) * (W.pow[1] - W.pow[0] - 1.1);
    const off = s.source.startsWith('official');
    if (off) add(at, 'pow', 'log', `${fmtT(s.at_s)} → ${camName(s.source)} · ${reasonRo(s.reason)}`, { seg: i });
    else ev.push({ at, agent: 'pow', kind: 'log', text: '', data: { seg: i, silent: true } });
  });
  add(W.pow[1] - 0.3, 'pow', 'result', `${segs.length - 1} tăieturi · fanul în ${Math.round(edl.metrics.fan_pov_ratio * 100)}% din clip`);

  add(W.hook[0], 'hook', 'start', 'Caut cea mai tare secundă pentru început');
  if (top) add(W.hook[0] + 0.8, 'hook', 'log', `Vârful: țipătul de la ${fmtT(top.t)} (${Math.round(top.strength * 100)}%)`);
  add(W.hook[0] + 1.6, 'hook', 'log', 'Îl mut la 0:00 și scriu textul în stilul festivalului', { move: true });
  add(W.hook[1] - 0.4, 'hook', 'result', `„${caption}”`, { caption });

  add(W.render[0], 'glow', 'log', `Verific lista de montaj: ${segs.length} segmente, sunetul tău continuu ✓`);
  add(W.render[0] + 0.6, 'glow', 'log', 'Randez 1080×1920 · 30 fps', { render: true });
  add(W.render[1], 'glow', 'done', 'Gata. Clipul tău arată ca de festival — și sună ca tine.');

  ev.sort((a, b) => a.at - b.at);
  const officials = Array.from(new Set(segs.filter((s) => s.source.startsWith('official')).map((s) => camName(s.source))));
  return {
    events: ev,
    windows: { glow: [0, W.render[1]], sync: [...W.sync], sent: [...W.sent], pow: [...W.pow], hook: [...W.hook], render: [...W.render] },
    total: W.render[1] + 0.2,
    results: {
      sync: { artist: SET.artist, song: SET.song, section: 'build-up → drop → refren', setTime: SET.clipAt, confidence: 0.94, offset: '+26:07.0' },
      sent: { peaks, ducked: sent.mix_plan.filter((m) => m.ambient_gain_db).length, topPeak: top },
      pow: { cuts: segs.length - 1, fanPov: edl.metrics.fan_pov_ratio, officials },
      hook: { caption, from: top?.t ?? 0 },
    },
  };
}

export function camName(source: string) {
  if (source.includes('drone')) return 'Dronă';
  if (source.includes('stage_cam')) return 'Camera de scenă';
  if (source.includes('behind')) return 'Din spatele artistului';
  return 'Tu';
}

function reasonRo(r: string) {
  if (r.includes('blocked')) return 'imaginea ta e blocată';
  if (r.includes('scale')) return 'arată mulțimea la drop';
  if (r.includes('sea of phones')) return 'marea de telefoane';
  return r;
}

export type AgentPhase = 'idle' | 'active' | 'done';

/** Drives a run in real time. speed 1 = ~23 s. Returns current time, visible events and per-agent phase/progress. */
export function useRun(script: RunScript | null, opts: { running: boolean; speed?: number }) {
  const [t, setT] = useState(0);
  const tRef = useRef(0);
  const last = useRef<number | null>(null);
  useEffect(() => {
    if (!script || !opts.running) { last.current = null; return; }
    let raf = 0;
    const tick = (now: number) => {
      if (last.current != null) tRef.current = Math.min(script.total, tRef.current + ((now - last.current) / 1000) * (opts.speed ?? 1));
      last.current = now;
      setT(tRef.current);
      if (tRef.current < script.total) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [script, opts.running, opts.speed]);

  const reset = () => { tRef.current = 0; last.current = null; setT(0); };
  const skipTo = (x: number) => { tRef.current = x; setT(x); };

  const state = useMemo(() => {
    if (!script) return null;
    const visible = script.events.filter((e) => e.at <= t);
    const phase = (k: keyof RunScript['windows']): AgentPhase => (t < script.windows[k][0] ? 'idle' : t < script.windows[k][1] ? 'active' : 'done');
    const progress = (k: keyof RunScript['windows']) => Math.min(1, Math.max(0, (t - script.windows[k][0]) / (script.windows[k][1] - script.windows[k][0])));
    const active: AgentId | 'render' | null = (['sync', 'sent', 'pow', 'hook', 'render'] as const).find((k) => phase(k) === 'active') ?? (t < script.windows.sync[0] ? 'glow' : null);
    return { visible, phase, progress, active, done: t >= script.total - 0.2 };
  }, [script, t]);

  return { t, state, reset, skipTo };
}
