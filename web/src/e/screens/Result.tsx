import { BackupNotice } from '../BackupNotice';
import { PlanReasons } from './PlanReasons';
import { Card } from '../../design/Card';
import { Button } from '../../design/Button';
import { SimulatedBadge } from '../../design/SimulatedBadge';
import { onScreen, type ChoirRun } from '../../shared/choir';
import { useCallback, useEffect, useRef, useState } from 'react';
import { useUniverse } from '../App';
import { AGENT, CLIPS, type AgentId } from '../../shared/data';
import { fetchTimeline, videosInEdit, type CrewClip } from '../../shared/crewClips';
import { MOMENT, type ClipKind, type RunScript } from '../../shared/pipeline';
import { analyserFor, levels } from '../../shared/audio';
import { count, fmtT, fmtViews } from '../../shared/format';
import { go } from '../../shared/router';
import { BeforeAfter, type BeforeAfterHandle } from '../BeforeAfter';
import { PostLink } from './PostLink';
import { PostStats } from './PostStats';
import { sourceLabel, type Snapshot } from '../../shared/stats';
import type { Post } from '../../shared/posts';

const IOS = /iPad|iPhone|iPod/.test(navigator.userAgent);

/** Before / after with the festival planet behind (concept E). A crew edit's "before" is one of the friends' angles. */
export function Result({ clipId, beforeSrc, afterSrc, downloadSrc, postClipId, results, isChoir, kind, crewId, choirRun, choirEventId, choirError, simulated, backup, backupSimulated, backupReason, onRerun }: { clipId: string; beforeSrc: string; afterSrc: string; downloadSrc: string | null; postClipId: string | null; results: RunScript['results']; isChoir: boolean; kind: ClipKind; crewId: string | null; choirRun?: ChoirRun; choirEventId?: string; choirError?: string | null; simulated: boolean; backup?: boolean; backupSimulated?: boolean; backupReason?: string | null; onRerun: () => void }) {
  const uni = useUniverse();
  const pair = useRef<BeforeAfterHandle>(null);
  const crew = kind === 'crew';
  const { angles, unreadable } = useEditAngles(crew ? crewId : null, results.crew?.angles ?? []);
  const [angle, setAngle] = useState<CrewClip | null>(null);
  const shownBefore = angle?.video_url ?? (beforeSrc || angles[0]?.video_url || '');
  const [post, setPost] = useState<Post | null>(null);
  const [latest, setLatest] = useState<Snapshot | null>(null);
  const clip = CLIPS.find((c) => c.id === clipId);
  const views = clip?.views ?? 31200; const raw = isChoir ? 24600 : clip?.rawViewsEstimate ?? 9800;
  const driveUniverse = useCallback((after: HTMLVideoElement) => {
    const an = analyserFor(after); if (uni) uni.levelSource = () => levels(an).rms;
    return () => { if (uni) uni.levelSource = null; };
  }, [uni]);
  const choirPhones = results.choir?.phones.length ?? 0;   // the phones in the edit; credits are one per fan, not per phone
  const choirLabel = choirPhones ? `CHOIR · ${count(choirPhones, 'telefon', 'telefoane')}` : 'CHOIR · Telefoane din public';
  const did = isChoir
    ? [['choir', 'CHOIR', `${count(choirPhones, 'telefon', 'telefoane')}, același moment`, 'montaj pe beat'], ['sync', 'SYNC', 'Telefoanele, pe ceasul concertului', 'potrivite cu sunetul camerei de scenă']]
    : whatTheAgentsDid(results);
  const angleCount = results.crew?.angles.length ?? 0;
  return (
    <div className={`result${kind === 'choir' ? ' choir-result' : ''}`}>
      <Card className="r-left">
        {backup && <BackupNotice simulated={backupSimulated} reason={backupReason} />}
        {simulated && <SimulatedBadge />}
        <span className="kicker">{isChoir ? choirLabel : crew ? `CREW · un clip din ${count(angleCount, 'unghi', 'unghiuri')}` : 'Montaj gata'}</span>
        <h2 className="title-m">{backup ? 'Exemplu de montaj' : isChoir ? 'Același moment, din public.' : crew ? 'Seara voastră, din toate unghiurile.' : 'Arată ca de festival. Sună ca tine.'}</h2>
        <details className="edit-details" open={window.innerWidth > 600}>
        <summary>Ce a schimbat GLOW</summary>
        <ul className="did">
          {did.map(([k, n, b2, s]) => <li key={n} style={{ ['--c' as string]: AGENT[k as AgentId].color }}><span>{n}</span><b>{b2}</b><small>{s}</small></li>)}
        </ul>
        </details>
        {postClipId && <PlanReasons key={postClipId} runId={postClipId} />}
        {kind === 'choir' && <section className="choir-credits" aria-label="Creditele clipului"><h3>Telefoanele din clip</h3>{choirError ? <p role="alert">Creditele nu au putut fi actualizate. {choirError}</p> : choirRun?.credits.length ? <ul>{choirRun.credits.map((credit, i) => <li key={`${credit.fan_label}-${i}`}><b>{credit.fan_label}</b>{credit.tiktok && <span>{credit.tiktok}</span>}<small>{onScreen(credit)}</small></li>)}</ul> : <p role="status">Creditele apar după ce clipul este gata.</p>}</section>}
        {angles.length > 0 && <AngleThumbs angles={angles} shown={angle} onPick={setAngle} />}
        {unreadable && <p className="angles-note" role="status">Nu am putut încărca unghiurile crew-ului.</p>}
      </Card>
      <BeforeAfter key={shownBefore} ref={pair} beforeSrc={shownBefore} afterSrc={afterSrc} beforeLabel={backup ? 'Clipul încărcat' : isChoir ? 'Un telefon' : crew ? `Înainte · ${angle?.user.display_name ?? 'un unghi'}` : 'Înainte'} afterLabel={backup ? 'Înregistrare de rezervă' : isChoir ? choirLabel : crew ? 'Clipul crew-ului' : 'După GLOW'} onAfterMounted={driveUniverse} />
      <div className="r-right">
        <Card heading={<>ECHO · exemplu <SimulatedBadge /></>} className="echo" style={{ ['--c' as string]: AGENT.echo.color }}>
          <div className="eb">
            <div><span style={{ height: `${Math.max(6, (raw / views) * 100)}%` }} /><b>{fmtViews(raw)}</b><small>{isChoir ? 'un fan' : 'brut'}</small></div>
            <div className="hi"><span style={{ height: '100%' }} /><b>{fmtViews(views)}</b><small>{isChoir ? 'CHOIR' : 'cu GLOW'}</small></div>
          </div>
          <p>{isChoir ? `Pentru contul festivalului și al artistului: același moment din ${choirPhones} unghiuri.` : `Brut: cam ${fmtViews(raw)}. Cu hook pe țipăt și tăieturi pe beat: ${(views / raw).toFixed(1).replace('.', ',')}× mai mult.`}</p>
          {post && latest && <p className="echo-real">Postarea ta: <b>{fmtViews(latest.views)}</b> vizualizări <em>{sourceLabel(latest.source)}</em></p>}
        </Card>
        {!isChoir && postClipId && <PostLink clipId={postClipId} onPost={setPost} />}
        {!isChoir && postClipId && post && <PostStats key={post.id} clipId={postClipId} post={post} onLatest={setLatest} />}
        <div className="trio">
          <Button variant="secondary" onClick={() => pair.current?.restart()}>↻ Din nou</Button>
          {downloadSrc ? <a className="btn-o" href={downloadSrc} download>Salvează</a> : <Button variant="secondary" disabled>Salvează</Button>}
          <Button variant="secondary" onClick={() => go(kind === 'choir' ? `/staff/choir${choirEventId ? `?${new URLSearchParams({ event: choirEventId, ...(choirRun?.festival ? { festival: choirRun.festival } : {}) })}` : ''}` : crew && crewId ? `/crew/${encodeURIComponent(crewId)}` : '/clips')}>Înapoi</Button>
        </div>
        {downloadSrc && IOS && <p className="save-hint">Pe iPhone, clipul se deschide: ține apăsat pe el ca să-l salvezi.</p>}
        {!isChoir && <Button variant="quiet" onClick={onRerun}>Refă montajul</Button>}
      </div>
    </div>
  );
}

/** The friends' angles in the edit, as small "before" thumbnails: one picked plays in the "before" phone. */
function AngleThumbs({ angles, shown, onPick }: { angles: CrewClip[]; shown: CrewClip | null; onPick: (angle: CrewClip) => void }) {
  return (
    <ul className="angles" aria-label="Unghiurile din clip">
      {angles.map((a) => (
        <li key={a.id}>
          <Button variant="secondary" aria-pressed={shown?.id === a.id} onClick={() => onPick(a)}>
            {a.poster_url ? <img src={a.poster_url} alt="" /> : <span className="angle-blank" />}
            <span>{a.user.display_name}{a.mine && ' (tu)'}</span>
          </Button>
        </li>
      ))}
    </ul>
  );
}

/** The crew's videos the edit shows. When the crew cannot be read, the angles are only counted and the page says so. */
function useEditAngles(crewId: string | null, sources: string[]): { angles: CrewClip[]; unreadable: boolean } {
  const [clips, setClips] = useState<CrewClip[]>([]);
  const [unreadable, setUnreadable] = useState(false);
  useEffect(() => {
    if (!crewId) return;
    let active = true;
    fetchTimeline(crewId).then(
      (timeline) => { if (active) setClips(timeline.clips); },
      () => { if (active) setUnreadable(true); },
    );
    return () => { active = false; };
  }, [crewId]);
  return { angles: videosInEdit(sources, clips), unreadable };
}

function whatTheAgentsDid({ sync, sent, pow, crew, hook }: RunScript['results']): string[][] {
  const screams = sent?.peaks.filter((p) => p.type === 'scream').length ?? 0;
  return [
    hook ? ['hook', 'HOOK', `Începe cu ${MOMENT[hook.kind] ?? hook.kind}`, `${fmtT(hook.from)} → 0:00`] : ['hook', 'HOOK', 'Clipul rămâne în ordinea lui', 'niciun moment nu l-a putut deschide'],
    crew
      ? ['crew', 'CREW', `${count(crew.cuts, 'tăietură', 'tăieturi')} pe beat · ${count(crew.angles.length, 'unghi', 'unghiuri')}`, 'sunetul unui singur telefon, continuu']
      : ['pow', 'POW', `${count(pow?.cuts ?? 0, 'tăietură', 'tăieturi')} pe beat · tu în ${Math.round((pow?.fanPov ?? 1) * 100)}%`, pow?.officials.join(' · ') || 'doar unghiul tău'],
    ['sent', 'SENT', [screams ? 'Vocea ta mai sus la țipete' : 'Sunetul tău, cum a fost', sent?.ducked ? 'vorba din jur mai încet' : ''].filter(Boolean).join(', '), 'niciun sunet adăugat'],
    sync?.status === 'ok'
      ? ['sync', 'SYNC', `${sync.artist} · «${sync.song}» · ${sync.setTime} în set`, 'potrivit cu sunetul camerei de scenă']
      : sync === null
        ? ['sync', 'SYNC', 'Unghiurile voastre, pe ceasul concertului', 'potrivite cu sunetul camerei de scenă']
        : ['sync', 'SYNC', 'Momentul din concert nu e sigur', 'fără camere oficiale'],
  ];
}
