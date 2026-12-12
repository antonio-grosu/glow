import { useCallback, useEffect, useState } from 'react';
import { fetchClip } from '../../shared/clips';
import { errorCopy } from '../../shared/errors';
import { fmtViews } from '../../shared/format';
import type { Post } from '../../shared/posts';
import { useStore } from '../../shared/store';
import { startConnect } from '../../shared/tiktok';
import {
  fetchPostStats, panelSourceLabel, refreshPostStats, REFETCH_MS, shortTime, trendPath, updatedAgo, type PostStats as Stats, type Snapshot,
} from '../../shared/stats';

type Load = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; stats: Stats; gone: boolean };
const TREND_W = 120;
const TREND_H = 28;
const NUMBERS: [keyof Pick<Snapshot, 'views' | 'likes' | 'comments' | 'shares'>, string][] = [['views', 'vizualizări'], ['likes', 'aprecieri'], ['comments', 'comentarii'], ['shares', 'distribuiri']];

/** A followed post's numbers (US-05, US-13): refetched every minute while open, "Reîmprospătează" at most once a minute. A post made without GLOW has no clip (clipId null). */
export function PostStats({ clipId, post, onLatest }: { clipId: string | null; post: Post; onLatest: (latest: Snapshot | null) => void }) {
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [waitS, setWaitS] = useState(0);
  const [refreshing, setRefreshing] = useState<'idle' | 'sending' | string>('idle');
  const [now, setNow] = useState(Date.now());

  const fetchAll = useCallback(async () => {
    if (!clipId) return { stats: await fetchPostStats(null, post.id), gone: post.status !== 'active' };
    const [stats, clip] = await Promise.all([fetchPostStats(clipId, post.id), fetchClip(clipId)]);
    return { stats, gone: clip.posts.find((p) => p.id === post.id)?.status !== 'active' };
  }, [clipId, post.id, post.status]);

  useEffect(() => {
    let active = true;
    const pull = () => fetchAll().then(
      ({ stats, gone }) => { if (active) setLoad({ kind: 'ready', stats, gone }); },
      (error: unknown) => { if (active) setLoad((l) => (l.kind === 'ready' ? l : { kind: 'error', message: errorCopy(error) })); },
    );
    void pull();
    const id = window.setInterval(() => { setNow(Date.now()); void pull(); }, REFETCH_MS);
    return () => { active = false; window.clearInterval(id); };
  }, [fetchAll]);

  const latest = load.kind === 'ready' ? load.stats.latest : null;
  useEffect(() => { onLatest(latest); }, [latest, onLatest]);
  useEffect(() => {
    if (waitS <= 0) return;
    const id = window.setTimeout(() => setWaitS((s) => s - 1), 1000);
    return () => window.clearTimeout(id);
  }, [waitS]);

  const refresh = async () => {
    setRefreshing('sending');
    try {
      const answer = await refreshPostStats(clipId, post.id);
      if (answer.kind === 'too_soon') setWaitS(answer.retryAfterS);
      else { setLoad((l) => ({ kind: 'ready', stats: answer.stats, gone: l.kind === 'ready' && l.gone })); setNow(Date.now()); }
      setRefreshing('idle');
    } catch (error) {
      setRefreshing(errorCopy(error));
    }
  };

  if (load.kind === 'loading') return <p className="post-note" role="status">Se încarcă statisticile…</p>;
  if (load.kind === 'error') return <p className="post-note" role="alert">Nu am putut încărca statisticile. {load.message}</p>;
  const { stats, gone } = load;
  const label = panelSourceLabel(stats);
  const trend = trendPath(stats.history, TREND_W, TREND_H);
  return (
    <section className="post-stats" aria-label="Statisticile postării">
      <header>
        <span>Statistici</span>
        {label && <em className={`stats-source ${stats.demo_tiktok ? 'simulated' : stats.source}`}>{label}</em>}
      </header>
      {!stats.latest && <p className="post-note">{gone ? 'Postarea nu mai există.' : 'Așteptăm primele cifre…'}</p>}
      {stats.latest && (
        <>
          <dl className="stats-numbers">
            {NUMBERS.map(([key, name]) => (
              <div key={key}><dt>{name}</dt><dd>{fmtViews(stats.latest![key])}{stats.latest!.source === 'simulated' && <em>simulat</em>}</dd></div>
            ))}
          </dl>
          {trend && (
            <svg className="stats-trend" viewBox={`0 0 ${TREND_W} ${TREND_H}`} preserveAspectRatio="none" role="img" aria-label={`Vizualizările în timp, din ${stats.history.length} măsurători`}>
              <path d={trend} />
            </svg>
          )}
          <p className="post-note">
            {gone ? 'Postarea nu mai există · statisticile nu se mai actualizează' : updatedAgo(stats.latest.fetched_at, now)}
            {!gone && stats.last_error && <span className="post-error"> · nu s-au putut actualiza · {shortTime(stats.latest.fetched_at)}</span>}
          </p>
        </>
      )}
      {stats.source === 'simulated' && <RealNumbersHint />}
      {!gone && (
        <div className="stats-refresh">
          <button className="btn-o" disabled={refreshing === 'sending' || waitS > 0} onClick={() => void refresh()}>{refreshing === 'sending' ? 'Se actualizează…' : 'Reîmprospătează'}</button>
          {waitS > 0 && <span role="status">Poți reîmprospăta peste {waitS} s</span>}
          {refreshing !== 'idle' && refreshing !== 'sending' && <span className="post-error" role="alert">{refreshing}</span>}
        </div>
      )}
    </section>
  );
}

/** Simulated numbers: invite to connect TikTok for real ones, or say why a demo connection keeps them simulated. */
function RealNumbersHint() {
  const connection = useStore((s) => s.user?.tiktok ?? null);
  if (!connection?.available) return null;
  if (connection.connected && connection.demo) return <p className="post-note">TikTok conectat în modul DEMO: cifrele sunt simulate.</p>;
  if (connection.connected) return null;
  return <p className="post-note">Cifrele sunt simulate. <button className="lnk" onClick={startConnect}>Conectează TikTok</button> ca să vezi cifrele reale.</p>;
}
