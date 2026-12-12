import { useEffect, useMemo, useRef, useState } from 'react';
import { useUniverse, Hud } from '../App';
import { AGENT, CLIPS, type AgentId } from '../../shared/data';
import { mediaUrl, posterUrl, useClipData, type Edl, type SentData } from '../../shared/media';
import { buildRun, camName, useRun, type RunScript } from '../../shared/pipeline';
import { analyserFor, levels } from '../../shared/audio';
import { fmtT, fmtViews } from '../../shared/format';
import { go } from '../../shared/router';
import { getState, useStore } from '../../shared/store';

type Phase = 'intro' | 'running' | 'flare' | 'result';
type St = ReturnType<typeof useRun>['state'];
const STEPS = [['sync', 'SYNC'], ['sent', 'SENT'], ['pow', 'POW'], ['hook', 'HOOK'], ['render', 'RANDARE']] as const;

/** The editing moment: close orbit around the festival planet, probes dock one by one around the holographic clip. */
export function Studio({ clipId, startInResult, onResult }: { clipId: string; startInResult: boolean; onResult: (v: boolean) => void }) {
  const uni = useUniverse();
  const data = useClipData(clipId);
  const festival = useStore((s) => s.festival);
  const isChoir = clipId === 'choir';
  const local = getState().localFile;
  const beforeSrc = local ?? mediaUrl(isChoir ? 'fan_04' : clipId.startsWith('fan_') ? clipId : 'fan_01');
  const afterName = isChoir ? 'choir' : 'glow_fan_01';
  const [phase, setPhase] = useState<Phase>(startInResult ? 'result' : 'intro');
  const [speed, setSpeed] = useState(1);
  const holo = useRef<HTMLDivElement>(null);
  const before = useRef<HTMLVideoElement>(null);
  const after = useRef<HTMLVideoElement>(null);
  const script = useMemo(() => (data ? buildRun(data.sent, data.edl, data.sent.duration) : null), [data]);
  const { t, state } = useRun(script, { running: phase === 'running', speed });

  useEffect(() => { onResult(phase === 'result'); }, [phase, onResult]);

  // the hologram is the anchor the probes dock around
  useEffect(() => {
    if (!uni || phase === 'result') return;
    const upd = () => holo.current && uni.setPanelRect(holo.current.getBoundingClientRect());
    upd(); addEventListener('resize', upd);
    return () => { removeEventListener('resize', upd); uni.setPanelRect(null); };
  }, [uni, phase]);

  useEffect(() => {
    if (phase !== 'intro' || !script) return;
    const v = before.current!; const a = analyserFor(v);
    if (uni) uni.levelSource = () => levels(a).rms;
    v.currentTime = 0; v.volume = 0.85; void v.play().catch(() => { v.muted = true; void v.play(); });
    const id = setTimeout(() => setPhase('running'), 1600);
    return () => clearTimeout(id);
  }, [phase, script, uni]);

  useEffect(() => {
    if (!uni || !state || phase !== 'running') return;
    uni.setBusy(true);
    uni.setActive(state.active === 'render' || state.active === 'glow' ? null : (state.active as AgentId));
  }, [uni, state?.active, phase]);

  const lastPeak = useRef(-1);
  useEffect(() => {
    if (!state) return;
    const n = state.visible.filter((e) => e.agent === 'sent' && e.data?.peak !== undefined).length - 1;
    if (n > lastPeak.current) { lastPeak.current = n; uni?.pulse(1.2); }
  }, [state?.visible.length, uni]);

  // render done: the hologram flares and materialises the edit, then we pull back to the result
  useEffect(() => {
    if (phase !== 'running' || !state?.done) return;
    setPhase('flare'); uni?.setActive(null); uni?.pulse(1.6);
    const v = after.current!; v.currentTime = 0; v.muted = true; void v.play();
  }, [state?.done, phase, uni]);
  // separate effect: changing the phase must not cancel the hand-off to the result
  useEffect(() => {
    if (phase !== 'flare') return;
    const id = setTimeout(() => { before.current?.pause(); uni?.setBusy(false); setPhase('result'); }, 2300);
    return () => clearTimeout(id);
  }, [phase, uni]);

  useEffect(() => () => { if (uni) { uni.levelSource = null; uni.setBusy(false); uni.setActive(null); } before.current?.pause(); }, [uni]);

  if (phase === 'result' && data) return <Result clipId={clipId} beforeSrc={beforeSrc} afterName={afterName} data={data} isChoir={isChoir} />;

  const caption = script?.results.hook.caption;
  return (
    <div className={`studio ph-${phase}`}>
      <div className="steps">
        {STEPS.map(([k, l], i) => {
          const ph = state ? state.phase(k) : 'idle';
          const c = k === 'render' ? 'var(--acc)' : AGENT[k].color;
          return (
            <div key={k} className={`step ${ph}`} style={{ ['--c' as string]: c }}>
              <span className="n">{ph === 'done' ? '✓' : `0${i + 1}`}</span>{l}
              {ph === 'active' && <span className="sb"><span style={{ width: `${(state!.progress(k) * 100).toFixed(1)}%` }} /></span>}
            </div>
          );
        })}
        <div className="ctl">
          <span className="clock">T+{fmtT(t)}</span>
          <button className={speed === 1 ? 'on' : ''} onClick={() => setSpeed(1)}>×1</button>
          <button className={speed === 2 ? 'on' : ''} onClick={() => setSpeed(2)}>×2</button>
          <button className="skip" onClick={() => setPhase('result')}>Sari la rezultat →</button>
        </div>
      </div>

      <div className="orbit-tag"><span className="kicker">Orbită joasă</span><b>{festival === 'beachplease' ? 'Beach, Please!' : 'NIBIRU'} · Main Stage</b></div>

      <div className="holo" ref={holo}>
        <div className="holo-frame">
          <video ref={before} className="v-before" src={beforeSrc} playsInline loop crossOrigin="anonymous" />
          <video ref={after} className="v-after" src={mediaUrl(afterName)} playsInline loop muted />
          <span className="scan" />
          {phase === 'flare' && <span className="flare" />}
        </div>
        <span className="holo-l">{phase === 'flare' ? 'Clipul tău, montat' : phase === 'intro' ? 'Clipul tău brut' : 'Clipul tău · în lucru'}</span>
        {state && state.phase('hook') !== 'idle' && caption && <span className={`holo-cap ${state.phase('hook') === 'done' ? 'on' : ''}`}>{caption}</span>}
      </div>

      <Findings script={script} state={state} />
      <Telemetry script={script} state={state} />
      {data && <Lanes sent={data.sent} edl={data.edl} state={state} />}
    </div>
  );
}

function Findings({ script, state }: { script: RunScript | null; state: St }) {
  if (!script || !state) return <div className="findings" />;
  const r = script.results;
  const done = (k: 'sync' | 'sent' | 'pow' | 'hook') => state.phase(k) === 'done';
  const items: { k: AgentId; title: string; b: string; s: string; show: boolean }[] = [
    { k: 'sync', title: 'Momentul exact', b: `${r.sync.artist} · «${r.sync.song}»`, s: `${r.sync.setTime} în set · ${Math.round(r.sync.confidence * 100)}% sigur`, show: done('sync') },
    { k: 'sent', title: 'Emoția ta', b: `${r.sent.peaks.filter((p) => p.type === 'scream').length} țipete · refrenul cântat`, s: 'vorba din jur atenuată · nimic adăugat', show: done('sent') },
    { k: 'pow', title: 'Unghiurile', b: `${r.pow.cuts} tăieturi · tu în ${Math.round(r.pow.fanPov * 100)}%`, s: r.pow.officials.join(' · '), show: done('pow') },
    { k: 'hook', title: 'Deschiderea', b: `țipătul de la ${fmtT(r.hook.from)} → 0:00`, s: 'textul în stilul festivalului', show: done('hook') },
  ];
  return (
    <div className="findings">
      <span className="kicker">Ce a aflat GLOW</span>
      {items.map((it) => (
        <div key={it.k} className={`fd ${it.show ? 'on' : ''}`} style={{ ['--c' as string]: AGENT[it.k].color }}>
          <span className="fd-k">{AGENT[it.k].name}<em>{it.title}</em></span>
          <b>{it.show ? it.b : '—'}</b>
          {it.show && <span>{it.s}</span>}
        </div>
      ))}
    </div>
  );
}

function Telemetry({ script, state }: { script: RunScript | null; state: St }) {
  const rows = [['sync', 'sync'], ['sent', 'sent'], ['pow', 'pow'], ['hook', 'hook'], ['glow', 'render']] as const;
  return (
    <Hud title="Telemetrie sonde" code="LIVE" className="telemetry">
      {rows.map(([k, w]) => {
        const a = AGENT[k];
        const ph = state ? state.phase(w) : 'idle';
        const pr = state ? state.progress(w) : 0;
        const ev = state ? state.visible.filter((e) => e.agent === k && e.text && (k !== 'glow' || e.at >= (script?.windows.render[0] ?? 0))) : [];
        const res = ev.find((e) => e.kind === 'result' || e.kind === 'done');
        const logs = ev.filter((e) => e.kind === 'log' || e.kind === 'start').slice(-3);
        const last = logs[logs.length - 1];
        const R = 9, C = 2 * Math.PI * R;
        return (
          <div key={k} className={`tr ${ph}`} style={{ ['--c' as string]: a.color }}>
            <svg className="dial" width="26" height="26" viewBox="0 0 26 26"><circle cx="13" cy="13" r={R} className="bg" /><circle cx="13" cy="13" r={R} className="fg" strokeDasharray={C} strokeDashoffset={C * (1 - (ph === 'done' ? 1 : pr))} /></svg>
            <div className="tr-b">
              <div className="tr-h"><b>{a.name}</b><span>{k === 'glow' ? 'Montaj și randare' : a.title}</span><em>{ph === 'idle' ? 'în zbor' : ph === 'active' ? 'andocat' : 'gata'}</em></div>
              {ph === 'active' && logs.slice(0, -1).map((e) => <p key={e.at + e.text} className="older">{e.text}</p>)}
              {ph === 'active' && last && <p className="typing" key={last.text}>{last.text}</p>}
              {res && <p className="res">{res.text}</p>}
            </div>
          </div>
        );
      })}
      <Signal />
    </Hud>
  );
}

/** Live level of the clip's own sound: the universe hears what the fan heard. */
function Signal() {
  const uni = useUniverse();
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let raf = 0; const hist: number[] = Array(36).fill(0);
    const f = () => {
      const l = uni?.levelSource?.() ?? 0; hist.push(Number.isFinite(l) ? l : 0); hist.shift();
      box.current?.querySelectorAll('i').forEach((el, i) => { (el as HTMLElement).style.transform = `scaleY(${Math.max(0.05, Math.min(1, hist[i] * 1.7)).toFixed(3)})`; });
      raf = requestAnimationFrame(f);
    };
    f(); return () => cancelAnimationFrame(raf);
  }, [uni]);
  return (
    <div className="signal">
      <span className="kicker"><span>Semnal clip · sunetul tău</span><span>48 kHz</span></span>
      <div className="bars" ref={box}>{Array.from({ length: 36 }, (_, i) => <i key={i} />)}</div>
    </div>
  );
}

function Lanes({ sent, edl, state }: { sent: SentData; edl: Edl; state: St }) {
  const dur = sent.duration; const total = edl.metrics.duration_s;
  const sp = state ? state.progress('sent') : 0;
  const segsShown = state ? state.visible.filter((e) => e.agent === 'pow' && e.data?.seg !== undefined).length : 0;
  const hp = state ? state.progress('hook') : 0;
  const rp = state ? state.progress('render') : 0;
  const peaksShown = state ? state.visible.filter((e) => e.agent === 'sent' && e.data?.peak !== undefined).map((e) => e.data!.peak as number) : [];
  const top = sent.peaks.find((p) => p.type === 'scream' && p.strength > 0.9);
  const poster = (src: string) => posterUrl(src.split(':')[1].replace('.mp4', ''));
  return (
    <Hud className="lanes">
      <div className="lane">
        <span className="lk" style={{ color: AGENT.sent.color }}>Seismograf emoție<small>SENT · la 0,5 s</small></span>
        <div className="seis">
          {sent.bins.map((b, i) => {
            const on = b.t / dur <= sp;
            const kind = b.scream > 0.3 ? 'sc' : b.singing > 0.3 ? 'si' : b.speech > 0.3 ? 'sp' : 'en';
            const h = Math.max(0.06, Math.max(b.energy * 0.85, b.scream, b.singing * 0.7));
            return <i key={i} className={`${kind} ${on ? 'on' : ''}`} style={{ height: `${(h * 100).toFixed(1)}%` }} />;
          })}
          {sent.peaks.map((p, i) => peaksShown.includes(i) && (
            <span key={i} className={`flag ${p.type}`} style={{ left: `${(p.t / dur) * 100}%` }}>{p.type === 'scream' ? `țipăt ${Math.round(p.strength * 100)}%` : 'refren'}</span>
          ))}
        </div>
      </div>
      <div className="lane">
        <span className="lk" style={{ color: AGENT.pow.color }}>Bandă de montaj<small>{segsShown ? `${total.toFixed(1).replace('.', ',')} s · ${edl.segments.length - 1} tăieturi` : 'POW · HOOK'}</small></span>
        <div className="strip">
          {edl.segments.map((s, i) => (
            <div key={i} className={`fr ${s.source.startsWith('official') ? 'off' : 'fan'} ${i < segsShown ? 'on' : ''} ${i === 0 && hp > 0.5 ? 'hook' : ''}`}
              style={{ left: `${(s.at_s / total) * 100}%`, width: `${((s.out_s - s.in_s) / total) * 100}%`, backgroundImage: `url(${poster(s.source)})` }}>
              <span>{i === 0 && hp > 0.5 ? 'HOOK' : s.source.startsWith('official') ? camName(s.source) : 'Tu'}</span>
            </div>
          ))}
          {rp > 0 && rp < 1 && <span className="playhead" style={{ left: `${rp * 100}%` }} />}
        </div>
        {top && hp > 0.25 && hp < 0.98 && (
          <svg className="hook-arc" viewBox="0 0 1000 100" preserveAspectRatio="none">
            <path d={`M ${(top.t / dur) * 1000} 8 C ${(top.t / dur) * 1000} 70, 60 30, 20 86`} />
          </svg>
        )}
      </div>
    </Hud>
  );
}

function Result({ clipId, beforeSrc, afterName, data, isChoir }: { clipId: string; beforeSrc: string; afterName: string; data: { sent: SentData; edl: Edl }; isChoir: boolean }) {
  const uni = useUniverse();
  const a = useRef<HTMLVideoElement>(null); const b = useRef<HTMLVideoElement>(null);
  const [sound, setSound] = useState<'after' | 'before'>('after');
  const [posted, setPosted] = useState(false);
  const clip = CLIPS.find((c) => c.id === clipId);
  const views = clip?.views ?? 31200; const raw = isChoir ? 24600 : clip?.rawViewsEstimate ?? 9800;
  const edl = data.edl;
  useEffect(() => {
    const A = a.current!, B = b.current!; A.currentTime = 0; B.currentTime = 0;
    const an = analyserFor(A); if (uni) uni.levelSource = () => levels(an).rms;
    A.muted = false; B.muted = true; void A.play().catch(() => { A.muted = true; void A.play(); }); void B.play();
    return () => { if (uni) uni.levelSource = null; };
  }, [uni]);
  useEffect(() => { if (a.current && b.current) { a.current.muted = sound !== 'after'; b.current.muted = sound !== 'before'; } }, [sound]);
  const restart = () => { if (a.current && b.current) { a.current.currentTime = 0; b.current.currentTime = 0; void a.current.play(); void b.current.play(); } };
  const did = isChoir
    ? [['choir', 'CHOIR', '214 telefoane, același refren', 'montaj pe beat · mozaic la drop'], ['sync', 'SYNC', 'Fiecare telefon aliniat la ±40 ms', 'pe ceasul scenei'], ['echo', 'ECHO', 'Pentru contul festivalului și al artistului', 'date simulate']]
    : [['hook', 'HOOK', 'Începe cu țipătul tău de la drop', `${fmtT(data.sent.peaks.find((p) => p.type === 'scream' && p.strength > 0.9)?.t ?? 19.4)} → 0:00`],
       ['pow', 'POW', `${edl.metrics.cuts} tăieturi pe beat · tu în ${Math.round(edl.metrics.fan_pov_ratio * 100)}%`, 'Dronă ×2 · Scenă · Din spatele artistului'],
       ['sent', 'SENT', 'Vocea ta mai sus la țipete, vorba −9 dB', 'niciun sunet adăugat'],
       ['sync', 'SYNC', 'Yeat · «Talk» · 00:26:07 în set', 'potrivit cu camerele oficiale']];
  return (
    <div className="result">
      <div className="r-left">
        <span className="kicker">{isChoir ? 'CHOIR · un clip din 214 telefoane' : 'Misiune încheiată'}</span>
        <h2 className="title-m">{isChoir ? 'Refrenul, cântat de toată plaja.' : 'Arată ca de festival. Sună ca tine.'}</h2>
        <ul className="did">
          {did.map(([k, n, b2, s]) => <li key={n} style={{ ['--c' as string]: AGENT[k as AgentId].color }}><span>{n}</span><b>{b2}</b><small>{s}</small></li>)}
        </ul>
      </div>
      <div className="pair">
        <figure className={sound === 'before' ? 'snd' : ''} onClick={() => setSound('before')}>
          <figcaption>{isChoir ? 'Un telefon' : 'Înainte'}</figcaption>
          <div className="ph"><video ref={b} src={beforeSrc} playsInline loop /></div>
          <span className="spk">{sound === 'before' ? '● sunet' : 'apasă pentru sunet'}</span>
        </figure>
        <figure className={`aft ${sound === 'after' ? 'snd' : ''}`} onClick={() => setSound('after')}>
          <figcaption>{isChoir ? 'CHOIR · 214 telefoane' : 'După GLOW'}</figcaption>
          <div className="ph glow"><video ref={a} src={mediaUrl(afterName)} playsInline loop /></div>
          <span className="spk">{sound === 'after' ? '● sunet' : 'apasă pentru sunet'}</span>
        </figure>
      </div>
      <div className="r-right">
        <Hud title="ECHO estimează" code="SIMULAT" className="echo" style={{ ['--c' as string]: AGENT.echo.color }}>
          <div className="eb">
            <div><span style={{ height: `${Math.max(6, (raw / views) * 100)}%` }} /><b>{fmtViews(raw)}</b><small>{isChoir ? 'un fan' : 'brut'}</small></div>
            <div className="hi"><span style={{ height: '100%' }} /><b>{fmtViews(views)}</b><small>{isChoir ? 'CHOIR' : 'cu GLOW'}</small></div>
          </div>
          <p>{isChoir ? 'Pentru contul festivalului și al artistului: același refren din 214 unghiuri.' : `Brut: cam ${fmtViews(raw)}. Cu hook pe țipăt și tăieturi pe beat: ${(views / raw).toFixed(1).replace('.', ',')}× mai mult.`}</p>
        </Hud>
        <button className={`btn wide ${posted ? 'done' : ''}`} onClick={() => setPosted(true)}>{posted ? '✓ Postat pe Instagram' : 'Postează pe Instagram'}</button>
        <div className="trio">
          <button className="btn-o" onClick={restart}>↻ Din nou</button>
          <button className="btn-o">Salvează</button>
          <button className="btn-o" onClick={() => go('/clips')}>Înapoi</button>
        </div>
        {!isChoir && <button className="lnk" onClick={() => go(`/studio/${clipId}`)}>Trimite iar sondele</button>}
      </div>
    </div>
  );
}
