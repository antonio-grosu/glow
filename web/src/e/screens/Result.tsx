import { useEffect, useRef, useState } from 'react';
import { useUniverse, Hud } from '../App';
import { AGENT, CLIPS, type AgentId } from '../../shared/data';
import { mediaUrl, type Edl, type SentData } from '../../shared/media';
import { analyserFor, levels } from '../../shared/audio';
import { fmtT, fmtViews } from '../../shared/format';
import { go } from '../../shared/router';

/** Before / after with the festival planet behind (concept E). */
export function Result({ clipId, beforeSrc, afterName, data, isChoir, onRerun }: { clipId: string; beforeSrc: string; afterName: string; data: { sent: SentData; edl: Edl }; isChoir: boolean; onRerun: () => void }) {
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
        {!isChoir && <button className="lnk" onClick={onRerun}>Trimite iar agenții în nucleu</button>}
      </div>
    </div>
  );
}
