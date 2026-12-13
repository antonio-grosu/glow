import { useCallback, useEffect, useRef, useState } from 'react';
import { useUniverse, Hud } from '../App';
import { AGENTS, CLIPS, FESTIVAL, type Clip } from '../../shared/data';
import { mediaUrl, posterUrl } from '../../shared/media';
import { count, fmtDur, fmtViews } from '../../shared/format';
import { go } from '../../shared/router';
import { useStore } from '../../shared/store';
import { isBackendReady } from '../../shared/backend';
import { errorCopy } from '../../shared/errors';
import { fetchMyTotals, type MyTotals } from '../../shared/stats';
import { badgeByFestival, fetchMyPerks } from '../../shared/perks';
import { FollowedView, useFollowed } from './Followed';
import {
  appendPage, BADGE, badgeOf, canRetry, fetchClip, fetchClips, isWorking, POLL_MS, retryClip, titleOf, whenOf, whereOf, whyFailed, withUpdates,
  type ClipBadge, type ClipSummary,
} from '../../shared/clips';

type Filter = 'all' | 'posted' | 'ready' | 'raw';
const inFilter = (c: Clip, f: Filter) => f === 'all' || (f === 'posted' ? c.status === 'posted' || c.status === 'choir' : f === 'ready' ? c.status === 'ready' : c.status === 'raw' || c.status === 'processing');

type BadgeFilter = 'all' | ClipBadge;
type ListFilter = BadgeFilter | 'external';
const inBadge = (clip: ClipSummary, filter: BadgeFilter) => filter === 'all' || badgeOf(clip) === filter;

/** The chips of "Clipurile mele" with their counts: the clips by status, then the TikToks followed without GLOW. */
export function clipFilters(clips: ClipSummary[], followed: number | null): [ListFilter, string, number | null][] {
  const byBadge: [BadgeFilter, string][] = [['all', 'Toate'], ['working', BADGE.working], ['ready', BADGE.ready], ['failed', BADGE.failed]];
  return [...byBadge.map(([key, label]): [ListFilter, string, number] => [key, label, clips.filter((clip) => inBadge(clip, key)).length]), ['external', 'Fără GLOW', followed]];
}

type List =
  | { kind: 'loading' }
  | { kind: 'simulated' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; clips: ClipSummary[]; next: string | null };

/** My clips: the fan's real clips from the API; the placeholder clips, labelled "simulat", when the backend is unreachable. */
export function Clips() {
  const demo = useStore((s) => s.demo);
  const [list, setList] = useState<List>({ kind: 'loading' });
  const [more, setMore] = useState<'idle' | 'loading' | string>('idle');
  const [stale, setStale] = useState(false);

  const load = useCallback(async () => {
    setList({ kind: 'loading' });
    if (demo) return setList({ kind: 'simulated' });
    try {
      const page = await fetchClips();
      setList({ kind: 'ready', clips: page.clips, next: page.next });
    } catch (error) {
      setList((await isBackendReady()) ? { kind: 'error', message: errorCopy(error) } : { kind: 'simulated' });
    }
  }, [demo]);
  useEffect(() => { void load(); }, [load]);

  const working = list.kind === 'ready' ? list.clips.filter(isWorking).map((clip) => clip.id).join(',') : '';
  useEffect(() => {
    if (!working) return;
    const id = window.setInterval(() => {
      Promise.all(working.split(',').map(fetchClip)).then(
        (fresh) => { setStale(false); setList((l) => (l.kind === 'ready' ? { ...l, clips: withUpdates(l.clips, fresh) } : l)); },
        () => setStale(true),
      );
    }, POLL_MS);
    return () => window.clearInterval(id);
  }, [working]);

  const loadMore = async () => {
    if (list.kind !== 'ready' || !list.next) return;
    setMore('loading');
    try {
      const page = await fetchClips(list.next);
      setList((l) => (l.kind === 'ready' ? { kind: 'ready', clips: appendPage(l.clips, page.clips), next: page.next } : l));
      setMore('idle');
    } catch (error) {
      setMore(errorCopy(error));
    }
  };

  const queued = (id: string) => setList((l) => (l.kind === 'ready'
    ? { ...l, clips: l.clips.map((clip) => (clip.id === id ? { ...clip, status: 'queued', ok: null, error: null } : clip)) } : l));

  if (list.kind === 'simulated') return <PlaceholderClips />;
  return (
    <div className="clips">
      <div className="orbit-note">
        <span className="kicker">Orbita ta</span>
        <h1 className="title-l">{list.kind === 'ready' ? `${count(list.clips.length, 'clip', 'clipuri')} pe orbită` : 'Clipurile tale'}</h1>
        <p>Fiecare clip trimis la GLOW: în lucru, gata de salvat sau de trimis din nou.</p>
      </div>
      <Hud title="Clipurile tale" code="BP-27 · 43,95°N 28,64°E" className="clips-panel">
        {list.kind === 'loading' && <p className="clips-state" role="status">Se încarcă clipurile…</p>}
        {list.kind === 'error' && (
          <div className="clips-state" role="alert">
            <p>Nu am putut încărca clipurile. {list.message}</p>
            <button className="btn-o" onClick={() => void load()}>Încearcă din nou</button>
          </div>
        )}
        {list.kind === 'ready' && <ClipList clips={list.clips} hasMore={list.next !== null} more={more} stale={stale} onMore={loadMore} onQueued={queued} />}
      </Hud>
      <AgentsLegend />
    </div>
  );
}

function ClipList({ clips, hasMore, more, stale, onMore, onQueued }: { clips: ClipSummary[]; hasMore: boolean; more: string; stale: boolean; onMore: () => void; onQueued: (id: string) => void }) {
  const [filter, setFilter] = useState<ListFilter>('all');
  const badges = useFestivalBadges();
  const followed = useFollowed();
  const followedCount = followed.followed.kind === 'ready' ? followed.followed.posts.length : null;
  return (
    <>
      <MyKpis />
      <div className="filters">
        {clipFilters(clips, followedCount).map(([k, l, n]) => (
          <button key={k} className={filter === k ? 'on' : ''} aria-pressed={filter === k} onClick={() => setFilter(k)}>{l}{n !== null && <i>{n}</i>}</button>
        ))}
      </div>
      {filter === 'external' ? <FollowedView {...followed} /> : (
        <>
          {stale && <p className="clips-note" role="status">Nu am putut actualiza clipurile în lucru · reîncerc</p>}
          {badges.kind === 'error' && <p className="clips-note" role="status">Insignele nu s-au încărcat. {badges.message}</p>}
          <div className="cards">
            <button className="card new" onClick={() => go('/upload')}>
              <span className="plus">+</span><b>Clip nou</b><span>{clips.length ? 'Lansează-l pe orbită' : 'Niciun clip încă'}</span>
            </button>
            {clips.filter((clip) => inBadge(clip, filter)).map((clip, i) => <ClipCard key={clip.id} clip={clip} i={i} onQueued={onQueued} badge={badges.kind === 'ready' ? badges.byFestival[clip.festival] ?? null : null} />)}
          </div>
          {hasMore && (
            <div className="clips-more">
              <button className="btn-o" disabled={more === 'loading'} onClick={onMore}>{more === 'loading' ? 'Se încarcă…' : 'Mai multe'}</button>
              {more !== 'idle' && more !== 'loading' && <span role="alert">{more}</span>}
            </div>
          )}
        </>
      )}
    </>
  );
}

const BADGE_CLASS: Record<ClipBadge, string> = { working: 's-proc', ready: 's-ready', failed: 's-fail' };

function ClipCard({ clip, i, onQueued, badge: creatorBadge }: { clip: ClipSummary; i: number; onQueued: (id: string) => void; badge: string | null }) {
  const v = useRef<HTMLVideoElement>(null);
  const [hover, setHover] = useState(false);
  const [retry, setRetry] = useState<'idle' | 'sending' | string>('idle');
  const [posterBroken, setPosterBroken] = useState(false);
  const badge = badgeOf(clip);
  const title = titleOf(clip);
  useEffect(() => { const el = v.current; if (!el) return; if (hover) { el.currentTime = 0; void el.play().catch(() => {}); } else el.pause(); }, [hover]);
  const sendAgain = async () => {
    setRetry('sending');
    try {
      await retryClip(clip.id);
      onQueued(clip.id);
      setRetry('idle');
    } catch (error) {
      setRetry(errorCopy(error));
    }
  };
  const body = (
    <>
      {clip.poster_url && !posterBroken ? <img src={clip.poster_url} alt={`Cadru din ${title}`} onError={() => setPosterBroken(true)} /> : <span className="card-blank" />}
      {badge !== 'failed' && <video ref={v} src={clip.after_url ?? clip.before_url ?? undefined} muted playsInline loop preload="none" />}
      <span className={`st ${BADGE_CLASS[badge]}`}>{BADGE[badge]}</span>
      {creatorBadge && <span className="card-badge" title={creatorBadge} aria-label={`Insignă: ${creatorBadge}`}>★</span>}
      <div className="ci">
        <b>{title}</b>
        <span>{whenOf(clip)} · {clip.duration_s != null ? fmtDur(clip.duration_s) : whereOf(clip)}</span>
        {badge === 'working' && <span className="pr"><i />GLOW lucrează</span>}
        {badge === 'failed' && <span className="why">{whyFailed(clip)}</span>}
      </div>
    </>
  );
  if (badge === 'failed') {
    return (
      <div className="card failed" style={{ animationDelay: `${0.08 + i * 0.05}s` }}>
        {body}
        {canRetry(clip) && (
          <div className="card-actions">
            <button className="btn-o" disabled={retry === 'sending'} onClick={() => void sendAgain()}>{retry === 'sending' ? 'Se trimite…' : 'Încearcă din nou'}</button>
            {retry !== 'idle' && retry !== 'sending' && <span role="alert">{retry}</span>}
          </div>
        )}
      </div>
    );
  }
  return (
    <button className={`card ${hover ? 'hover' : ''}`} style={{ animationDelay: `${0.08 + i * 0.05}s` }} onClick={() => go(`/${badge === 'ready' ? 'result' : 'studio'}/${clip.id}`)}
      onMouseEnter={() => setHover(true)} onMouseLeave={() => setHover(false)}>
      {body}
    </button>
  );
}

/** The placeholder clips' totals, labelled "simulat". Completion is never shown (Q7). */
function SimulatedKpis() {
  const views = CLIPS.filter((c) => c.status === 'posted').reduce((s, c) => s + (c.views ?? 0), 0);
  return (
    <div className="kpis">
      <div><b>{fmtViews(views)}</b><span>vizualizări <em>simulat</em></span></div>
      <div><b>1</b><span>clip în CHOIR</span></div>
    </div>
  );
}

type Totals = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; totals: MyTotals };

/** The fan's totals from the linked posts (US-05 AC6), labelled "simulat" when any number is simulated. */
function MyKpis() {
  const [load, setLoad] = useState<Totals>({ kind: 'loading' });
  useEffect(() => {
    let active = true;
    fetchMyTotals().then(
      (totals) => { if (active) setLoad({ kind: 'ready', totals }); },
      (error: unknown) => { if (active) setLoad({ kind: 'error', message: errorCopy(error) }); },
    );
    return () => { active = false; };
  }, []);
  const totals = load.kind === 'ready' ? load.totals : null;
  const shown = (n: number | undefined) => (n === undefined ? '…' : fmtViews(n));
  const simulated = totals?.simulated && <em>simulat</em>;
  return (
    <>
      <div className="kpis">
        <div><b>{shown(totals?.views)}</b><span>vizualizări {simulated}</span></div>
        <div><b>{shown(totals?.shares)}</b><span>distribuiri {simulated}</span></div>
        <div><b>{shown(totals?.posts)}</b><span>{totals?.posts === 1 ? 'clip postat' : 'clipuri postate'}</span></div>
      </div>
      {totals?.posts === 0 && <p className="clips-note">Leagă un TikTok ca să vezi statistici.</p>}
      {load.kind === 'error' && <p className="clips-note" role="alert">Totalurile nu s-au încărcat. {load.message}</p>}
    </>
  );
}

type Badges = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; byFestival: Record<string, string> };

/** The fan's creator badge per festival, shown on that festival's clips (US-07 AC6). */
function useFestivalBadges(): Badges {
  const [badges, setBadges] = useState<Badges>({ kind: 'loading' });
  useEffect(() => {
    let active = true;
    fetchMyPerks().then(
      (perks) => { if (active) setBadges({ kind: 'ready', byFestival: badgeByFestival(perks) }); },
      (error: unknown) => { if (active) setBadges({ kind: 'error', message: errorCopy(error) }); },
    );
    return () => { active = false; };
  }, []);
  return badges;
}

function AgentsLegend() {
  const [tick, setTick] = useState(0);
  useEffect(() => { const id = setInterval(() => setTick((t) => t + 1), 3000); return () => clearInterval(id); }, []);
  return (
    <Hud title="Sonde active" code="8 / 8" className="probes-legend">
      <ul>
        {AGENTS.filter((a) => a.id !== 'glow').map((a, i) => (
          <li key={a.id} style={{ ['--c' as string]: a.color }}><i /><b>{a.name}</b><span key={tick}>{a.ambient[(tick + i) % a.ambient.length]}</span></li>
        ))}
      </ul>
    </Hud>
  );
}

/** The placeholder clips, for the demo and when the backend cannot be reached: the moons around the planet. */
function PlaceholderClips() {
  const uni = useUniverse();
  const festival = useStore((s) => s.festival);
  const [filter, setFilter] = useState<Filter>('all');
  const [tick, setTick] = useState(0);
  useEffect(() => { const id = setInterval(() => setTick((t) => t + 1), 3000); return () => clearInterval(id); }, []);
  const f = FESTIVAL[festival];

  return (
    <div className="clips">
      <div className="orbit-note">
        <span className="kicker">Orbita ta · {f.family === 'NIBIRU' ? 'NIBIRU' : 'Beach, Please!'} · Noaptea 4 · simulat</span>
        <h1 className="title-l">6 clipuri pe orbită</h1>
        <p>Fiecare lună e un clip filmat de tine aici. Verde: postat. Galben: gata. Alb: așteaptă GLOW.</p>
      </div>

      <Hud title="Clipurile tale" code="SIMULAT" className="clips-panel">
        <SimulatedKpis />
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

      <AgentsLegend />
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
