import { useEffect, useRef, useState } from 'react';
import { useUniverse, Hud } from '../App';
import { AGENT, CLIPS, type AgentId } from '../../shared/data';
import { MOMENT, type RunScript } from '../../shared/pipeline';
import { analyserFor, levels } from '../../shared/audio';
import { count, fmtT, fmtViews } from '../../shared/format';
import { go } from '../../shared/router';
import { PostLink } from './PostLink';
import { PostStats } from './PostStats';
import { sourceLabel, type Snapshot } from '../../shared/stats';
import type { Post } from '../../shared/posts';

const IOS = /iPad|iPhone|iPod/.test(navigator.userAgent);

/** Before / after with the festival planet behind (concept E). */
export function Result({ clipId, beforeSrc, afterSrc, downloadSrc, postClipId, results, isChoir, simulated, onRerun }: { clipId: string; beforeSrc: string; afterSrc: string; downloadSrc: string | null; postClipId: string | null; results: RunScript['results']; isChoir: boolean; simulated: boolean; onRerun: () => void }) {
  const uni = useUniverse();
  const a = useRef<HTMLVideoElement>(null); const b = useRef<HTMLVideoElement>(null);
  const [sound, setSound] = useState<'after' | 'before'>('after');
  const [post, setPost] = useState<Post | null>(null);
  const [latest, setLatest] = useState<Snapshot | null>(null);
  const clip = CLIPS.find((c) => c.id === clipId);
  const views = clip?.views ?? 31200; const raw = isChoir ? 24600 : clip?.rawViewsEstimate ?? 9800;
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
    : whatTheAgentsDid(results);
  return (
    <div className="result">
      <div className="r-left">
        <span className="kicker">{isChoir ? 'CHOIR · un clip din 214 telefoane' : 'Misiune încheiată'}{simulated && ' · simulat'}</span>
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
          <div className="ph glow"><video ref={a} src={afterSrc} playsInline loop /></div>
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
          {post && latest && <p className="echo-real">Postarea ta: <b>{fmtViews(latest.views)}</b> vizualizări <em>{sourceLabel(latest.source)}</em></p>}
        </Hud>
        {postClipId && <PostLink clipId={postClipId} onPost={setPost} />}
        {postClipId && post && <PostStats key={post.id} clipId={postClipId} post={post} onLatest={setLatest} />}
        <div className="trio">
          <button className="btn-o" onClick={restart}>↻ Din nou</button>
          {downloadSrc ? <a className="btn-o" href={downloadSrc} download>Salvează</a> : <button className="btn-o">Salvează</button>}
          <button className="btn-o" onClick={() => go('/clips')}>Înapoi</button>
        </div>
        {downloadSrc && IOS && <p className="save-hint">Pe iPhone, clipul se deschide: ține apăsat pe el ca să-l salvezi.</p>}
        {!isChoir && <button className="lnk" onClick={onRerun}>Trimite iar agenții în nucleu</button>}
      </div>
    </div>
  );
}

function whatTheAgentsDid({ sync, sent, pow, hook }: RunScript['results']): string[][] {
  const screams = sent?.peaks.filter((p) => p.type === 'scream').length ?? 0;
  return [
    hook ? ['hook', 'HOOK', `Începe cu ${MOMENT[hook.kind] ?? hook.kind}`, `${fmtT(hook.from)} → 0:00`] : ['hook', 'HOOK', 'Clipul rămâne în ordinea lui', 'niciun moment nu l-a putut deschide'],
    ['pow', 'POW', `${count(pow?.cuts ?? 0, 'tăietură', 'tăieturi')} pe beat · tu în ${Math.round((pow?.fanPov ?? 1) * 100)}%`, pow?.officials.join(' · ') || 'doar unghiul tău'],
    ['sent', 'SENT', [screams ? 'Vocea ta mai sus la țipete' : 'Sunetul tău, cum a fost', sent?.ducked ? 'vorba din jur mai încet' : ''].filter(Boolean).join(', '), 'niciun sunet adăugat'],
    sync?.status === 'ok'
      ? ['sync', 'SYNC', `${sync.artist} · «${sync.song}» · ${sync.setTime} în set`, 'potrivit cu sunetul camerei de scenă']
      : ['sync', 'SYNC', 'Momentul din concert nu e sigur', 'fără camere oficiale'],
  ];
}
