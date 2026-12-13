import { Card } from '../../design/Card';
import { SimulatedBadge } from '../../design/SimulatedBadge';
import { BackupNotice } from '../BackupNotice';
import { useEffect, useRef, useState } from 'react';
import { useCore } from '../App';
import { AGENT, type AgentId } from '../../shared/data';
import type { GlowRun } from '../../shared/backend';
import { posterUrl, type Edl, type SentData } from '../../shared/media';
import { angleName, phoneName, camName, MOMENT, replayLimit, useRun, type RunEvent, type RunScript } from '../../shared/pipeline';
import { analyserFor, levels } from '../../shared/audio';
import { count, fmtT } from '../../shared/format';
import { go } from '../../shared/router';

type Phase = 'intro' | 'running' | 'assembling' | 'done';
const STEPS: ('sync' | 'sent' | 'pow' | 'hook' | 'plan' | 'render')[] = ['sync', 'sent', 'pow', 'hook', 'plan', 'render'];

/**
 * The editing moment, inside GLOW's core (concept A): the clip dissolves into the planet, the agent-moons
 * work one by one, and the edit comes back out exactly where the result screen will show it.
 */
export function CoreStudio({ clipId, beforeSrc, glowRun, script, crewId, queued = false, onDone, onRetry }: { clipId: string; beforeSrc: string; glowRun: GlowRun; script: RunScript; crewId: string | null; queued?: boolean; onDone: () => void; onRetry: () => void }) {
  const world = useCore();
  const local = clipId.startsWith('local-');
  const crew = script.cutter === 'crew';
  const { sent, edl } = glowRun.input;
  const [phase, setPhase] = useState<Phase>('intro');
  const [speed, setSpeed] = useState(1);
  const [dissolved, setDissolved] = useState(false);
  const before = useRef<HTMLVideoElement>(null);
  const assembleVid = useRef<HTMLVideoElement>(null);
  const assembleBox = useRef<HTMLDivElement>(null);

  const { t, state } = useRun(script, { running: phase === 'running' && !glowRun.error && !queued, speed, limit: replayLimit(glowRun.input, glowRun.finished) });

  // start: play the raw clip with sound, then dissolve it into the planet
  useEffect(() => {
    if (phase !== 'intro') return;
    const v = before.current!;
    const a = analyserFor(v);
    if (world) world.levelSource = () => levels(a).rms;
    v.volume = 0.85; v.currentTime = 0;
    let active = true;
    void v.play().catch(() => { if (active) { v.muted = true; void v.play().catch(() => undefined); } });
    const id = setTimeout(() => {
      setPhase('running');
      world?.dissolve(v, v.getBoundingClientRect(), () => setDissolved(true));
    }, 1300);
    return () => { active = false; clearTimeout(id); v.pause(); };
  }, [phase, world]);

  // agents -> moons
  useEffect(() => {
    if (!world || !state || phase !== 'running') return;
    const act = state.active === 'render' || state.active === 'plan' || state.active === 'glow' ? null : state.active === 'pow' ? script.cutter : state.active;
    world.setActive(act as AgentId | null);
    world.setBusy(1);
  }, [world, state?.active, phase, script.cutter]);

  // scream peaks hit the planet
  const lastPeak = useRef(-1);
  useEffect(() => {
    if (!state) return;
    const peaks = state.visible.filter((e) => e.agent === 'sent' && e.data?.peak !== undefined);
    if (peaks.length - 1 > lastPeak.current) { lastPeak.current = peaks.length - 1; world?.pulse(1.4); }
  }, [state?.visible.length, world]);

  // done -> the edit comes back out of the planet
  useEffect(() => {
    if (phase !== 'running' || !state?.done) return;
    setPhase('assembling');
    world?.setActive(null); world?.setBusy(0);
    const v = assembleVid.current!; v.currentTime = 0; v.muted = true;
    let started = false;
    const go2 = () => {
      if (started) return; started = true;
      world?.assemble(v, assembleBox.current!.getBoundingClientRect(), () => {
        before.current?.pause();
        setPhase('done');
        onDone();
      });
    };
    // wait for a real decoded frame, otherwise the particles sample an empty (white) texture
    void v.play().then(() => {
      if ('requestVideoFrameCallback' in v) (v as HTMLVideoElement & { requestVideoFrameCallback: (cb: () => void) => void }).requestVideoFrameCallback(() => go2());
      else setTimeout(go2, 120);
    }).catch(go2);
    setTimeout(go2, 900);
  }, [state?.done, phase, world]);

  useEffect(() => {
    if (!glowRun.error) return;
    world?.setActive(null); world?.setBusy(0);
  }, [glowRun.error, world]);

  useEffect(() => () => { if (world) world.levelSource = null; before.current?.pause(); }, [world]);

  return (
    <div className={`core-studio ph-${phase} ${dissolved ? 'dissolved' : ''} ${script.cutter === 'choir' ? 'choir-studio' : ''}`} >
      <div className="studio-top">
        <div className="steps">
          {STEPS.filter((k) => k !== 'plan' || script.hasPlan).map((k, i) => {
            const ph = state ? state.phase(k) : 'idle';
            const agent = k === 'render' ? null : AGENT[k === 'pow' ? script.cutter : k === 'plan' ? 'glow' : k];
            return (
              <div key={k} className={`step ${ph}`} style={{ ['--c' as string]: agent?.color ?? 'var(--acc)' }}>
                <span className="step-i">{ph === 'done' ? '✓' : i + 1}</span><span>{agent?.name ?? 'Randare'}</span>
                {ph === 'active' && <span className="step-bar"><span style={{ width: `${(state!.progress(k) * 100).toFixed(1)}%` }} /></span>}
              </div>
            );
          })}
        </div>
        <div className="studio-ctl">
          {queued && <span role="status">În așteptare</span>}
          <span className="clock">{fmtT(t)}</span>
          <button className={speed === 1 ? 'on' : ''} aria-pressed={speed === 1} onClick={() => setSpeed(1)}>×1</button>
          <button className={speed === 2 ? 'on' : ''} aria-pressed={speed === 2} onClick={() => setSpeed(2)}>×2</button>
          <button className="skip" disabled={!glowRun.afterSrc} onClick={() => { before.current?.pause(); world?.setActive(null); world?.setBusy(0); onDone(); }}>Sari la rezultat →</button>
        </div>
      </div>

      <aside className="studio-left">
        <div className="before-card">
          <span className="eyebrow">{crew ? 'Înainte · un unghi brut' : 'Înainte · clipul tău brut'}</span>
          <div className="phone"><video ref={before} src={beforeSrc || undefined} poster={local ? undefined : posterUrl(clipId.startsWith('fan_') ? clipId : 'fan_01')} playsInline loop crossOrigin="anonymous" /></div>
        </div>
        <div className="inside-card">
          <span className="eyebrow">GLOW analizează clipul</span>
          <AudioMeter />
          <p>Sunetul și reacțiile tale ghidează montajul.</p>
        </div>
        <Findings script={script} state={state} />
      </aside>

      <Card className="studio-right">
        <Console script={script} state={state} glowRun={glowRun} />
        {glowRun.error && (
          <div className="run-error">
            <b>GLOW nu a putut termina clipul</b>
            <p>{glowRun.error}</p>
            {import.meta.env.DEV && glowRun.errorDetail && <details className="run-error-detail"><summary>detalii</summary><code>{glowRun.errorDetail}</code></details>}
            <div className="run-error-actions">
              {glowRun.canRetry && <button className="btn-o" onClick={onRetry}>↻ Încearcă din nou</button>}
              {script.cutter === 'choir'
                ? <button className="btn-o" onClick={() => go('/staff/choir')}>Înapoi la CHOIR</button>
                : crew
                ? <button className="btn-o" onClick={() => go(crewId ? `/crew/${encodeURIComponent(crewId)}` : '/crew')}>{glowRun.errorCode === 'cannot_combine' ? 'Adăugați videoclipuri' : 'Înapoi la crew'}</button>
                : <button className="btn-o" onClick={() => go('/upload')}>Alt clip</button>}
            </div>
          </div>
        )}
      </Card>

      {(sent || edl) && <Timeline sent={sent ?? undefined} edl={edl} script={script} state={state} />}

      <div className="assemble-box" ref={assembleBox}><video ref={assembleVid} src={glowRun.afterSrc ?? undefined} playsInline muted /></div>
    </div>
  );
}

function AudioMeter() {
  const world = useCore();
  const bars = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let raf = 0; const hist: number[] = Array(28).fill(0);
    const f = () => {
      const l = world?.levelSource?.() ?? 0; hist.push(l); hist.shift();
      bars.current?.querySelectorAll('i').forEach((el, i) => { (el as HTMLElement).style.transform = `scaleY(${Math.max(0.06, Math.min(1, hist[i] * 1.6)).toFixed(3)})`; });
      raf = requestAnimationFrame(f);
    };
    f(); return () => cancelAnimationFrame(raf);
  }, [world]);
  return <div className="meter" ref={bars}>{Array.from({ length: 28 }, (_, i) => <i key={i} />)}</div>;
}

type St = ReturnType<typeof useRun>['state'];

function Findings({ script, state }: { script: RunScript; state: St }) {
  if (!state) return null;
  const { sync, sent, pow, crew, choir, hook } = script.results;
  const done = (k: 'sync' | 'sent' | 'pow' | 'hook') => state.phase(k) === 'done';
  const screams = sent ? sent.peaks.filter((p) => p.type === 'scream').length : 0;
  const sings = sent ? sent.peaks.some((p) => p.type === 'singing') : false;
  return (
    <div className="findings">
      {done('sync') && sync && (
        <div className="find" style={{ ['--c' as string]: AGENT.sync.color }}>
          <span className="find-k">SYNC</span>
          {sync.status === 'ok' ? (
            <>
              <b>{sync.artist} · «{sync.song}»</b>
              <span>la {sync.setTime} în set · {sync.section}</span>
            </>
          ) : (
            <>
              <b>Momentul din concert nu e sigur</b>
              <span>fără camere oficiale · doar unghiul tău</span>
            </>
          )}
          <span className="conf"><i style={{ width: `${sync.confidence * 100}%` }} />{Math.round(sync.confidence * 100)}% sigur</span>
        </div>
      )}
      {done('sync') && sync === null && (
        <div className="find" style={{ ['--c' as string]: AGENT.sync.color }}>
          <span className="find-k">SYNC</span>
          <b>Unghiurile voastre, pe ceasul concertului</b>
        </div>
      )}
      {done('sent') && sent && (
        <div className="find" style={{ ['--c' as string]: AGENT.sent.color }}>
          <span className="find-k">SENT</span>
          <b>{[count(screams, 'țipăt', 'țipete'), sings && 'refrenul cântat'].filter(Boolean).join(' · ')}</b>
          <span>{sent.ducked ? 'vorba din jur atenuată · ' : ''}nimic adăugat</span>
        </div>
      )}
      {done('sent') && sent === null && (
        <div className="find" style={{ ['--c' as string]: AGENT.sent.color }}>
          <span className="find-k">SENT</span>
          <b>Emoția fiecărui unghi</b>
          <span>nimic adăugat</span>
        </div>
      )}
      {done('pow') && pow && (
        <div className="find" style={{ ['--c' as string]: AGENT.pow.color }}>
          <span className="find-k">POW</span>
          <b>{count(pow.cuts, 'tăietură', 'tăieturi')} · tu în {Math.round(pow.fanPov * 100)}%</b>
          <span>{pow.officials.join(' · ') || 'doar unghiul tău'}</span>
        </div>
      )}
      {done('pow') && crew && (
        <div className="find" style={{ ['--c' as string]: AGENT.crew.color }}>
          <span className="find-k">CREW</span>
          <b>{count(crew.cuts, 'tăietură', 'tăieturi')} pe beat · {count(crew.angles.length, 'unghi', 'unghiuri')}</b>
          <span>sunetul unui singur telefon, continuu</span>
        </div>
      )}
      {done('pow') && choir && (
        <div className="find" style={{ ['--c' as string]: AGENT.choir.color }}>
          <span className="find-k">CHOIR</span>
          <b>{count(choir.cuts, 'tăietură', 'tăieturi')} pe beat · {count(choir.phones.length, 'telefon', 'telefoane')}</b>
          <span>sunetul unui singur telefon, continuu</span>
        </div>
      )}
      {done('hook') && hook !== undefined && (
        <div className="find" style={{ ['--c' as string]: AGENT.hook.color }}>
          <span className="find-k">HOOK</span>
          {hook ? (
            <>
              <b>„{hook.caption}”</b>
              <span>{MOMENT[hook.kind] ?? hook.kind} de la {fmtT(hook.from)} → 0:00</span>
            </>
          ) : <b>Clipul rămâne în ordinea lui</b>}
        </div>
      )}
    </div>
  );
}

/** GLOW's own rows (its plan, then the render) show its lines from their window, and the run's last line in the render's. */
const inWindow = (e: RunEvent, [from, to]: [number, number]) => e.at >= from && e.at < to;

function Console({ script, state, glowRun }: { script: RunScript; state: St; glowRun: GlowRun }) {
  const rows: { k: 'glow' | 'sync' | 'sent' | 'pow' | 'crew' | 'choir' | 'hook'; w: 'sync' | 'sent' | 'pow' | 'hook' | 'plan' | 'render'; title?: string }[] = [
    { k: 'sync', w: 'sync' }, { k: 'sent', w: 'sent' }, { k: script.cutter, w: 'pow' }, { k: 'hook', w: 'hook' },
    { k: 'glow', w: 'plan', title: 'Planifică montajul' }, { k: 'glow', w: 'render', title: 'Montaj și randare' },
  ];
  return (
    <div className="console">
      {glowRun.mode === 'backup' && <BackupNotice simulated={glowRun.backupSimulated} reason={glowRun.simulatedWhy} />}
      <div className="console-head">
        <span className="eyebrow">Agenții la lucru{glowRun.input.event && <b className="run-event">{glowRun.input.event}</b>}</span>
        {glowRun.mode === 'backup' ? null : glowRun.mode === 'simulated'
          ? <span title={glowRun.simulatedWhy ?? undefined}><SimulatedBadge /></span>
          : glowRun.error
            ? <span className="live stopped"><i />oprit</span>
            : <span className="live"><i />{glowRun.mode === 'live' ? 'live' : 'conectez'}</span>}
      </div>
      {rows.filter(({ w }) => w !== 'plan' || script.hasPlan).map(({ k, w, title }) => {
        const a = AGENT[k];
        const ph = state ? state.phase(w) : 'idle';
        const ev = state ? state.visible.filter((e) => e.agent === k && e.text && (k !== 'glow' || inWindow(e, script.windows[w]) || (w === 'render' && e.kind === 'done'))) : [];
        const res = ev.find((e) => e.kind === 'result' || e.kind === 'done');
        const logs = ev.filter((e) => e.kind === 'log' || e.kind === 'start').slice(-3);
        return (
          <div key={w} className={`crow ${ph}`} style={{ ['--c' as string]: a.color }}>
            <div className="crow-h">
              <span className="c-dot" />
              <b>{a.name}</b>
              <span className="crow-t">{title ?? a.title}</span>
              <span className="crow-s">{ph === 'idle' ? 'așteaptă' : ph === 'active' ? 'lucrează' : 'gata'}</span>
            </div>
            {ph !== 'idle' && (
              <div className="crow-b">
                {ph === 'active' && logs.map((e, i) => <p key={e.at + e.text} className={i === logs.length - 1 ? 'last' : ''}>{e.text}</p>)}
                {w === 'render' && ph === 'active' && <div className="render-bar"><span style={{ width: `${(state!.progress('render') * 100).toFixed(1)}%` }} /></div>}
                {res && <p className="res">{res.text}</p>}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** The emotion lane needs SENT's timeline; a crew edit has it only once finished, so its cuts show first. */
function Timeline({ sent, edl, script, state }: { sent?: SentData; edl?: Edl; script: RunScript; state: St }) {
  const powEvents = state ? state.visible.filter((e) => e.agent === script.cutter && e.data?.seg !== undefined).length : 0;
  const cutter = AGENT[script.cutter];
  const angles = script.results.crew?.angles ?? script.results.choir?.phones;
  const hookP = state ? state.progress('hook') : 0;
  const renderP = state ? state.progress('render') : 0;
  const total = edl?.metrics.duration_s ?? 1;
  const hook = script.results.hook;
  return (
    <div className="timeline glass">
      {sent && <EmotionLane sent={sent} state={state} />}
      <div className="lane">
        <span className="lane-k" style={{ color: cutter.color }}>Montaj<small>{cutter.name} · HOOK</small>{edl && powEvents > 0 && <small className="lane-n">{total.toFixed(1).replace('.', ',')} s · {count(edl.metrics.cuts, 'tăietură', 'tăieturi')}</small>}</span>
        <div className="lane-body edl">
          {edl?.segments.map((s, i) => {
            const on = i < powEvents;
            const off = s.source.startsWith('official');
            const hooked = i === 0 && !!hook && hookP > 0.45;
            return (
              <div key={i} className={`seg ${off ? 'off' : 'fan'} ${on ? 'on' : ''} ${hooked ? 'hooked' : ''}`}
                style={{ left: `${(s.at_s / total) * 100}%`, width: `${((s.out_s - s.in_s) / s.speed / total) * 100}%`, transitionDelay: `${i * 0.02}s` }} title={s.reason}>
                <span>{hooked ? 'HOOK' : off ? camName(s.source) : angles ? (script.cutter === 'choir' ? phoneName(angles, s.source) : angleName(angles, s.source)) : 'Tu'}</span>
              </div>
            );
          })}
          {hook && sent && hookP > 0.3 && hookP < 0.95 && (
            <div className={`hook-ghost ${hookP > 0.45 ? 'moved' : ''}`} style={{ ['--from' as string]: `${(hook.from / sent.duration) * 100}%` }}>
              <span>{MOMENT[hook.kind] ?? hook.kind} {Math.round(hook.strength * 100)}% → 0:00</span>
            </div>
          )}
          {renderP > 0 && renderP < 1 && <div className="scan render" style={{ left: `${renderP * 100}%` }} />}
        </div>
      </div>
    </div>
  );
}

function EmotionLane({ sent, state }: { sent: SentData; state: St }) {
  const W = 1000, H = 64;
  const dur = sent.duration;
  const pts = sent.bins.map((b) => [(b.t / dur) * W, H - Math.max(b.energy, b.scream * 1.0, b.singing * 0.8) * (H - 6)] as const);
  const area = `M0,${H} ` + pts.map(([x, y], i) => (i === 0 ? `L${x},${y}` : `L${x},${y}`)).join(' ') + ` L${W},${H} Z`;
  const line = pts.map(([x, y], i) => `${i ? 'L' : 'M'}${x},${y}`).join(' ');
  const sentP = state ? state.progress('sent') : 0;
  const shownPeaks = state ? state.visible.filter((e) => e.agent === 'sent' && e.data?.peak !== undefined).map((e) => e.data!.peak as number) : [];
  const speech = sent.mix_plan.filter((m) => m.ambient_gain_db);
  return (
    <div className="lane">
      <span className="lane-k" style={{ color: AGENT.sent.color }}>Emoție<small>SENT</small></span>
      <div className="lane-body">
        <svg viewBox={`0 0 ${W} ${H}`} preserveAspectRatio="none">
          <defs>
            <linearGradient id="emo" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor={AGENT.sent.color} stopOpacity=".55" /><stop offset="1" stopColor={AGENT.sent.color} stopOpacity="0" /></linearGradient>
            <clipPath id="reveal"><rect x="0" y="0" width={W * sentP} height={H} /></clipPath>
          </defs>
          <g clipPath="url(#reveal)">
            <path d={area} fill="url(#emo)" />
            <path d={line} fill="none" stroke={AGENT.sent.color} strokeWidth="1.6" vectorEffect="non-scaling-stroke" />
          </g>
        </svg>
        {speech.map((m, i) => sentP > 0.3 && (
          <div key={i} className="zone" style={{ left: `${(m.start / dur) * 100}%`, width: `${((m.end - m.start) / dur) * 100}%` }}><span>vorbă · {m.ambient_gain_db} dB</span></div>
        ))}
        {sent.peaks.map((p, i) => shownPeaks.includes(i) && (
          <div key={i} className={`pin ${p.type}`} style={{ left: `${(p.t / dur) * 100}%`, width: p.type === 'scream' ? undefined : `${((p.end - p.t) / dur) * 100}%` }}>
            <span>{p.type === 'scream' ? `țipăt ${Math.round(p.strength * 100)}%` : p.type === 'cheering' ? 'urale' : 'refren cântat'}</span>
          </div>
        ))}
        {sentP > 0 && sentP < 1 && <div className="scan" style={{ left: `${sentP * 100}%` }} />}
      </div>
    </div>
  );
}
