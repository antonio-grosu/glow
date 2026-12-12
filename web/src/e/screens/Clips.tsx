import { useEffect, useRef, useState } from 'react';
import { useUniverse, Hud } from '../App';
import { AGENTS, CLIPS, FESTIVAL, type Clip } from '../../shared/data';
import { mediaUrl, posterUrl } from '../../shared/media';
import { fmtDur, fmtViews } from '../../shared/format';
import { go } from '../../shared/router';
import { useStore } from '../../shared/store';

type Filter = 'all' | 'posted' | 'ready' | 'raw';
const inFilter = (c: Clip, f: Filter) => f === 'all' || (f === 'posted' ? c.status === 'posted' || c.status === 'choir' : f === 'ready' ? c.status === 'ready' : c.status === 'raw' || c.status === 'processing');

/** My clips: the fan's clips are moons around the planet where they were filmed. */
export function Clips() {
  const uni = useUniverse();
  const festival = useStore((s) => s.festival);
  const [filter, setFilter] = useState<Filter>('all');
  const [tick, setTick] = useState(0);
  useEffect(() => { const id = setInterval(() => setTick((t) => t + 1), 3000); return () => clearInterval(id); }, []);
  const views = CLIPS.filter((c) => c.status === 'posted').reduce((s, c) => s + (c.views ?? 0), 0);
  const f = FESTIVAL[festival];

  return (
    <div className="clips">
      <div className="orbit-note">
        <span className="kicker">Orbita ta · {f.family === 'NIBIRU' ? 'NIBIRU' : 'Beach, Please!'} · Noaptea 4</span>
        <h1 className="title-l">6 clipuri pe orbită</h1>
        <p>Fiecare lună e un clip filmat de tine aici. Verde: postat. Galben: gata. Alb: așteaptă GLOW.</p>
      </div>

      <Hud title="Clipurile tale" code="BP-27 · 43,95°N 28,64°E" className="clips-panel">
        <div className="kpis">
          <div><b>{fmtViews(views)}</b><span>vizualizări <em>simulat</em></span></div>
          <div><b>71%</b><span>văzute complet <em>simulat</em></span></div>
          <div><b>1</b><span>clip în CHOIR</span></div>
        </div>
        <div className="filters">
          {([['all', 'Toate'], ['posted', 'Postate'], ['ready', 'Gata'], ['raw', 'Brute']] as [Filter, string][]).map(([k, l]) => (
            <button key={k} className={filter === k ? 'on' : ''} onClick={() => setFilter(k)}>{l}<i>{CLIPS.filter((c) => inFilter(c, k)).length}</i></button>
          ))}
        </div>
        <div className="cards">
          <button className="card new" onClick={() => go('/upload')}>
            <span className="plus">+</span><b>Clip nou</b><span>Lansează-l pe orbită</span>
          </button>
          {CLIPS.filter((c) => inFilter(c, filter)).map((c, i) => <Card key={c.id} c={c} i={i} tick={tick} onHover={(on) => uni?.setHoverClip(on ? c.id : null)} />)}
        </div>
      </Hud>

      <Hud title="Sonde active" code="8 / 8" className="probes-legend">
        <ul>
          {AGENTS.filter((a) => a.id !== 'glow').map((a, i) => (
            <li key={a.id} style={{ ['--c' as string]: a.color }}><i /><b>{a.name}</b><span key={tick}>{a.ambient[(tick + i) % a.ambient.length]}</span></li>
          ))}
        </ul>
      </Hud>
    </div>
  );
}

const ST: Record<Clip['status'], [string, string]> = { posted: ['Postat', 's-posted'], ready: ['Gata', 's-ready'], raw: ['Brut', 's-raw'], processing: ['În lucru', 's-proc'], choir: ['CHOIR', 's-choir'] };

function Card({ c, i, tick, onHover }: { c: Clip; i: number; tick: number; onHover: (on: boolean) => void }) {
  const v = useRef<HTMLVideoElement>(null);
  const [hover, setHover] = useState(false);
  const src = c.status === 'posted' && c.glow ? c.glow : c.media;
  useEffect(() => { const el = v.current; if (!el) return; if (hover) { el.currentTime = 0; void el.play().catch(() => {}); } else el.pause(); }, [hover]);
  const open = () => (c.status === 'posted' || c.status === 'ready' ? go(`/result/${c.id}`) : c.status === 'choir' ? go('/result/choir') : go(`/studio/${c.id}`));
  const proc = AGENTS[1 + (tick % 4)];
  return (
    <button className={`card ${hover ? 'hover' : ''}`} style={{ animationDelay: `${0.08 + i * 0.05}s` }} onClick={open}
      onMouseEnter={() => { setHover(true); onHover(true); }} onMouseLeave={() => { setHover(false); onHover(false); }}>
      <img src={posterUrl(src)} alt="" />
      <video ref={v} src={mediaUrl(src)} muted playsInline loop preload="none" />
      <span className={`st ${ST[c.status][1]}`}>{ST[c.status][0]}</span>
      <div className="ci">
        <b>{c.title}</b>
        <span>{c.when} · {fmtDur(c.duration)}</span>
        {c.views != null && <span className="vw">{fmtViews(c.views)} <em>sim</em></span>}
        {c.status === 'raw' && <span className="go">Dă-i GLOW →</span>}
        {c.status === 'processing' && <span className="pr" style={{ ['--c' as string]: proc.color }}><i />{proc.name} lucrează</span>}
      </div>
    </button>
  );
}
