/**
 * The GLOW run as the studio plays it: a timed script of the agents' work, built from their results. In a live run
 * the results arrive from the backend one agent at a time and the script never plays ahead of them (replayLimit);
 * in a simulated run they are the placeholder data. SYNC -> SENT -> POW -> HOOK -> GLOW's plan -> render; a crew edit
 * has CREW in POW's place, cutting between friends' angles; CHOIR cuts between fans' phones.
 */
import { useEffect, useMemo, useRef, useState } from 'react';
import type { AgentId } from './data';
import { SET } from './data';
import type { Edl, SentData, SentPeak } from './media';
import { count, fmtT } from './format';
import type { PlanStep } from './plan';

export type RunKind = 'start' | 'log' | 'result' | 'done';
export interface RunEvent {
  at: number;            // seconds after the run starts (at speed 1)
  agent: AgentId;
  kind: RunKind;
  text: string;
  /** structured payload for visualisations */
  data?: Record<string, unknown>;
}

export interface SyncInfo { status: 'ok' | 'unsure' | 'not_found'; artist: string | null; song: string | null; section: string | null; setTime: string | null; confidence: number }
export interface HookInfo { caption: string; from: number; kind: string; strength: number }
/**
 * What the agents found so far; undefined until the agent has run. hook is null when HOOK found no moment to open with.
 * sync and sent are null when the agent ran but its answer cannot be read yet: a crew edit's SYNC and SENT results stay
 * with each angle on the server until the edit is finished, then the soundtrack's are read. plan stays undefined in a
 * run from before GLOW's planning step.
 */
export interface RunInput { event?: string; sync?: SyncInfo | null; sent?: SentData | null; edl?: Edl; hook?: HookInfo | null; plan?: PlanStep | null }

export type ClipKind = 'solo' | 'crew' | 'choir';
/** The agent that picks the shots: POW for a fan's own clip, CREW for a crew edit. */
export type Cutter = 'pow' | 'crew' | 'choir';

export interface RunScript {
  cutter: Cutter;
  hasPlan: boolean;
  events: RunEvent[];
  windows: Record<'glow' | 'sync' | 'sent' | 'pow' | 'hook' | 'plan' | 'render', [number, number]>;
  total: number;
  results: {
    sync?: SyncInfo | null;
    sent?: { peaks: SentPeak[]; ducked: number } | null;
    pow?: { cuts: number; fanPov: number; officials: string[] };
    crew?: { cuts: number; angles: string[] };
    choir?: { cuts: number; phones: string[] };
    hook?: HookInfo | null;
  };
}

const W = { glow: [0, 1.3], sync: [1.3, 5.9], sent: [5.9, 11.0], pow: [11.0, 15.4], hook: [15.4, 18.8], plan: [18.8, 21.4], render: [21.4, 26.0] } as const;
const HOLD_S = 0.7;

export const MOMENT: Record<string, string> = {
  scream_drop: 'țipătul de la drop', scream: 'țipătul', singing_chorus: 'refrenul cântat', singing: 'cântatul', cheering: 'uralele',
};

/** What the studio calls the clips a run works on: the fan's clip, the crew's angles, or the fans' phones. */
const WORDING: Record<Cutter, { received: string; sent: string; listen: string; placed: string; emotion: string; done: string }> = {
  pow: {
    received: 'Am primit clipul', sent: 'Trimit clipul la agenți: SYNC → SENT → POW → HOOK', listen: 'Ascult clipul și caut momentul în concert',
    placed: 'Unghiurile voastre, pe ceasul concertului', emotion: 'Emoția fiecărui unghi · nimic adăugat', done: 'Gata. Clipul tău arată ca de festival — și sună ca tine.',
  },
  crew: {
    received: 'Am primit unghiurile crew-ului', sent: 'Trimit unghiurile la agenți: SYNC → SENT → CREW → HOOK', listen: 'Ascult fiecare unghi și caut momentul în concert',
    placed: 'Unghiurile voastre, pe ceasul concertului', emotion: 'Emoția fiecărui unghi · nimic adăugat', done: 'Gata. Clipul tău arată ca de festival — și sună ca tine.',
  },
  choir: {
    received: 'Am primit telefoanele publicului', sent: 'Trimit telefoanele la agenți: SYNC → SENT → CHOIR → HOOK', listen: 'Ascult fiecare telefon și caut momentul în concert',
    placed: 'Fiecare telefon, pe ceasul concertului', emotion: 'Cine cântă pe fiecare telefon · nimic adăugat', done: 'Gata. Același moment, din tot publicul.',
  },
};

export function buildRun({ sync, sent, edl, hook, plan }: RunInput, clipKind: ClipKind = 'solo'): RunScript {
  const cutter: Cutter = clipKind === 'solo' ? 'pow' : clipKind;
  const words = WORDING[cutter];
  const ev: RunEvent[] = [];
  const add: Add = (at, agent, kind, text, data) => { ev.push({ at, agent, kind, text, data }); };

  add(0.0, 'glow', 'start', words.received);
  add(0.6, 'glow', 'log', words.sent);

  add(W.sync[0], 'sync', 'start', words.listen);
  add(W.sync[0] + 1.5, 'sync', 'log', 'Corelez sunetul cu sunetul camerei de scenă…', { correlating: true });
  if (sync?.status === 'ok') {
    add(W.sync[0] + 3.0, 'sync', 'log', `Potrivire găsită: ${sync.setTime} în setul ${sync.artist}`);
    add(W.sync[1] - 0.3, 'sync', 'result', `${sync.artist} · «${sync.song}» · ${sync.section}`, { confidence: sync.confidence });
  } else if (sync) {
    add(W.sync[1] - 0.3, 'sync', 'result', sync.status === 'unsure' ? 'Nu sunt sigur unde e clipul în concert · fără camere oficiale' : 'Nu am găsit clipul în concert · rămâne doar unghiul tău', { confidence: sync.confidence });
  } else if (sync === null) {
    add(W.sync[1] - 0.3, 'sync', 'result', words.placed);
  }

  add(W.sent[0], 'sent', 'start', 'Ascult emoția: țipete, refren cântat, energie');
  if (sent) {
    const span = W.sent[1] - W.sent[0] - 1.2;
    sent.peaks.forEach((p, i) => add(W.sent[0] + 0.8 + (span * (p.t / Math.max(1, sent.duration))), 'sent', 'log', peakLabel(p), { peak: i }));
    sent.mix_plan.filter((m) => m.ambient_gain_db).forEach((m) => add(W.sent[0] + 1.4, 'sent', 'log', `Vorbă în apropiere ${fmtT(m.start)}–${fmtT(m.end)} → ${m.ambient_gain_db} dB`));
    add(W.sent[1] - 0.3, 'sent', 'result', sent.peaks.length ? `${count(sent.peaks.length, 'moment', 'momente')} de emoție · nimic adăugat, doar mixat` : 'Nicio reacție puternică · sunetul rămâne cum e');
  } else if (sent === null) {
    add(W.sent[1] - 0.3, 'sent', 'result', words.emotion);
  }

  if (cutter === 'pow') addPowShots(add, ev, edl);
  else addFanShots(add, ev, edl, cutter);

  addHook(add, hook);
  addPlan(add, plan);
  addRender(add, edl, words.done);

  ev.sort((a, b) => a.at - b.at);
  return {
    cutter,
    hasPlan: plan !== undefined,
    events: ev,
    windows: { glow: [0, W.render[1]], sync: [...W.sync], sent: [...W.sent], pow: [...W.pow], hook: [...W.hook], plan: [...W.plan], render: [...W.render] },
    total: W.render[1] + 0.2,
    results: {
      sync,
      sent: sent && { peaks: sent.peaks, ducked: sent.mix_plan.filter((m) => m.ambient_gain_db).length },
      pow: cutter === 'pow' && edl ? { cuts: edl.metrics.cuts, fanPov: edl.metrics.fan_pov_ratio, officials: Array.from(new Set(edl.segments.filter((s) => s.source.startsWith('official')).map((s) => camName(s.source)))) } : undefined,
      crew: cutter === 'crew' && edl ? { cuts: edl.metrics.cuts, angles: anglesOf(edl) } : undefined,
      choir: cutter === 'choir' && edl ? { cuts: edl.metrics.cuts, phones: anglesOf(edl) } : undefined,
      hook,
    },
  };
}

type Add = (at: number, agent: AgentId, kind: RunKind, text: string, data?: Record<string, unknown>) => void;

function addPowShots(add: Add, ev: RunEvent[], edl: Edl | undefined) {
  add(W.pow[0], 'pow', 'start', 'Aleg unghiurile: tu rămâi vedeta, camerele oficiale arată scara');
  if (edl) {
    const segs = edl.segments;
    segs.forEach((s, i) => {
      const at = W.pow[0] + 0.5 + (i / segs.length) * (W.pow[1] - W.pow[0] - 1.1);
      if (s.source.startsWith('official')) add(at, 'pow', 'log', `${fmtT(s.at_s)} → ${camName(s.source)} · ${reasonRo(s.reason)}`, { seg: i });
      else ev.push({ at, agent: 'pow', kind: 'log', text: '', data: { seg: i, silent: true } });
    });
    add(W.pow[1] - 0.3, 'pow', 'result', `${count(edl.metrics.cuts, 'tăietură', 'tăieturi')} · fanul în ${Math.round(edl.metrics.fan_pov_ratio * 100)}% din clip`);
  }
}

/** CREW's and CHOIR's shots: every change of fan source is a line, a shot that stays on the same source only lights its segment. */
function addFanShots(add: Add, ev: RunEvent[], edl: Edl | undefined, cutter: 'crew' | 'choir') {
  const crew = cutter === 'crew';
  add(W.pow[0], cutter, 'start', crew ? 'Tai între unghiurile voastre, pe beat, pe sunetul unui singur telefon' : 'Tai între telefoanele publicului, pe beat, pe sunetul unui singur telefon');
  if (!edl) return;
  const sources = anglesOf(edl);
  const name = crew ? angleName : phoneName;
  const segs = edl.segments;
  segs.forEach((s, i) => {
    const at = W.pow[0] + 0.5 + (i / segs.length) * (W.pow[1] - W.pow[0] - 1.1);
    if (i > 0 && s.source === segs[i - 1].source) ev.push({ at, agent: cutter, kind: 'log', text: '', data: { seg: i, silent: true } });
    else add(at, cutter, 'log', `${fmtT(s.at_s)} → ${name(sources, s.source)}`, { seg: i });
  });
  const shown = crew ? count(sources.length, 'unghi', 'unghiuri') : count(sources.length, 'telefon', 'telefoane');
  add(W.pow[1] - 0.3, cutter, 'result', `${count(edl.metrics.cuts, 'tăietură', 'tăieturi')} pe beat · ${shown}`);
}

function addHook(add: Add, hook: HookInfo | null | undefined) {
  add(W.hook[0], 'hook', 'start', 'Caut cea mai tare secundă pentru început');
  if (hook) {
    add(W.hook[0] + 0.8, 'hook', 'log', `Vârful: ${MOMENT[hook.kind] ?? hook.kind}, la ${fmtT(hook.from)} (${Math.round(hook.strength * 100)}%)`);
    add(W.hook[0] + 1.6, 'hook', 'log', 'Îl mut la 0:00 și scriu textul în stilul festivalului', { move: true });
    add(W.hook[1] - 0.4, 'hook', 'result', `„${hook.caption}”`, { caption: hook.caption });
  } else if (hook === null) {
    add(W.hook[1] - 0.4, 'hook', 'result', 'Niciun moment nu poate deschide clipul · rămâne în ordine');
  }
}

/** GLOW's planning step: Claude's plan says its first reason; when the rules planned the edit, the step says so. */
function addPlan(add: Add, plan: PlanStep | null | undefined) {
  if (plan === undefined) return;
  add(W.plan[0], 'glow', 'start', 'Planific montajul din ce au găsit agenții, în regulile festivalului');
  if (plan) add(W.plan[1] - 0.4, 'glow', 'result', plan.used === 'llm' ? plan.lead : 'Plan din reguli · montajul agenților rămâne');
}

function addRender(add: Add, edl: Edl | undefined, doneText: string) {
  if (edl) {
    add(W.render[0], 'glow', 'log', `Verific lista de montaj: ${count(edl.segments.length, 'segment', 'segmente')}, sunetul tău continuu ✓`);
    add(W.render[0] + 0.6, 'glow', 'log', `Randez ${edl.output.width}×${edl.output.height} · ${edl.output.fps} fps`, { render: true });
  }
  add(W.render[1], 'glow', 'done', doneText);
}

/** The fan sources the edit shows, in the order they first appear: a crew edit's angles. */
export const anglesOf = (edl: Edl) => [...new Set(edl.segments.map((s) => s.source).filter((source) => source.startsWith('fan:')))];

export const angleName = (angles: string[], source: string) => `Unghiul ${angles.indexOf(source) + 1}`;

export const phoneName = (phones: string[], source: string) => `Telefonul ${phones.indexOf(source) + 1}`;

/** How far the script may play: just into the first agent whose result has not arrived yet, to the end once all have. */
export function replayLimit({ sync, sent, edl, hook, plan }: RunInput, finished: boolean): number {
  if (sync === undefined) return W.sync[0] + HOLD_S;
  if (sent === undefined) return W.sent[0] + HOLD_S;
  if (!edl && plan === undefined) return W.pow[0] + HOLD_S;
  if (hook === undefined) return W.hook[0] + HOLD_S;
  if (plan === null && !finished) return W.plan[0] + HOLD_S;
  if (!finished) return W.render[0] + HOLD_S;
  return Infinity;
}

/** The placeholder data as a finished run. SYNC's answer comes from the demo set list. */
export function simulatedInput(sent: SentData, edl: Edl): RunInput {
  const top = [...sent.peaks].filter((p) => p.type === 'scream').sort((a, b) => b.strength - a.strength)[0];
  const caption = edl.overlays.find((o) => o.type === 'text')?.text;
  return {
    sync: { status: 'ok', artist: SET.artist, song: SET.song, section: 'build-up → drop → refren', setTime: SET.clipAt, confidence: 0.94 },
    sent,
    edl,
    hook: top && caption ? { caption, from: top.t, kind: 'scream_drop', strength: top.strength } : null,
    plan: { used: 'rules' },
  };
}

function peakLabel(p: SentPeak) {
  if (p.type === 'scream') return `Țipăt la ${fmtT(p.t)} · ${Math.round(p.strength * 100)}%`;
  if (p.type === 'cheering') return `Urale ${fmtT(p.t)}–${fmtT(p.end)}`;
  return `Refren cântat ${fmtT(p.t)}–${fmtT(p.end)}`;
}

export function camName(source: string) {
  if (source.includes('drone')) return 'Dronă';
  if (source.includes('stage_cam')) return 'Camera de scenă';
  if (source.includes('behind')) return 'Din spatele artistului';
  return 'Tu';
}

function reasonRo(r: string) {
  if (r.includes('blocked')) return 'imaginea ta e blocată';
  if (r.includes("fan's view")) return 'imaginea ta nu se vede bine';
  if (r.includes('scale')) return 'arată mulțimea la drop';
  if (r.includes('sea of phones')) return 'marea de telefoane';
  return r;
}

export type AgentPhase = 'idle' | 'active' | 'done';

/**
 * Drives a run in real time. speed 1 = ~26 s; the clock waits at `limit` (see replayLimit). Returns current time,
 * visible events and per-agent phase/progress.
 */
export function useRun(script: RunScript | null, opts: { running: boolean; speed?: number; limit?: number }) {
  const [t, setT] = useState(0);
  const tRef = useRef(0);
  const last = useRef<number | null>(null);
  useEffect(() => {
    if (!script || !opts.running) { last.current = null; return; }
    let raf = 0;
    const tick = (now: number) => {
      if (last.current != null) tRef.current = Math.min(script.total, opts.limit ?? Infinity, tRef.current + ((now - last.current) / 1000) * (opts.speed ?? 1));
      last.current = now;
      setT(tRef.current);
      if (tRef.current < script.total) raf = requestAnimationFrame(tick);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [script, opts.running, opts.speed, opts.limit]);

  const reset = () => { tRef.current = 0; last.current = null; setT(0); };
  const skipTo = (x: number) => { tRef.current = x; setT(x); };

  const state = useMemo(() => {
    if (!script) return null;
    const visible = script.events.filter((e) => e.at <= t);
    const phase = (k: keyof RunScript['windows']): AgentPhase => (t < script.windows[k][0] ? 'idle' : t < script.windows[k][1] ? 'active' : 'done');
    const progress = (k: keyof RunScript['windows']) => Math.min(1, Math.max(0, (t - script.windows[k][0]) / (script.windows[k][1] - script.windows[k][0])));
    const active: AgentId | 'plan' | 'render' | null = (['sync', 'sent', 'pow', 'hook', 'plan', 'render'] as const).find((k) => (k !== 'plan' || script.hasPlan) && phase(k) === 'active') ?? (t < script.windows.sync[0] ? 'glow' : null);
    return { visible, phase, progress, active, done: t >= script.total - 0.2 };
  }, [script, t]);

  return { t, state, reset, skipTo };
}
