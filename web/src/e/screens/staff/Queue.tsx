import { useCallback, useEffect, useRef, useState } from 'react';
import { Hud } from '../../App';
import { BeforeAfter } from '../../BeforeAfter';
import { titleOf, whenOf, whereOf } from '../../../shared/clips';
import { FESTIVAL, FESTIVALS, type FestivalId } from '../../../shared/data';
import { errorCopy } from '../../../shared/errors';
import { fmtViews } from '../../../shared/format';
import {
  fetchQueue, fetchWorkload, MAX_NOTE_CHARS, noteProblem, reviewClip, STATUS_WORD, statusOf, withPage, withReview, withRollback, withSaved,
  type Decision, type Filters, type Queue as QueueData, type ReviewStatus, type StaffClip, type StaffShare,
} from '../../../shared/staff';
import { useStore } from '../../../shared/store';

type Load = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; queue: QueueData };
type View = 'queue' | 'workload';
const STATUS_FILTERS: [ReviewStatus | null, string][] = [[null, 'Toate'], ['new', 'Noi'], ['approved', 'Aprobate'], ['rejected', 'Respinse']];

/** "De revizuit" (US-12): my share of the GLOW clips, approved or rejected for reposting. */
export function Queue() {
  const me = useStore((s) => s.user?.display_name ?? null);
  const [view, setView] = useState<View>('queue');
  const [filters, setFilters] = useState<Filters>({ status: 'new', festival: null });
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [more, setMore] = useState<'idle' | 'loading' | string>('idle');
  const [openId, setOpenId] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);
  const latest = useRef<QueueData | null>(null);
  const generation = useRef(0);
  if (load.kind === 'ready') latest.current = load.queue;

  const loadQueue = useCallback(async (wanted: Filters) => {
    const mine = ++generation.current;
    setLoad({ kind: 'loading' });
    setMore('idle');
    try {
      const queue = await fetchQueue(wanted);
      if (mine === generation.current) setLoad({ kind: 'ready', queue });
    } catch (error) {
      if (mine === generation.current) setLoad({ kind: 'error', message: errorCopy(error) });
    }
  }, []);
  useEffect(() => { void loadQueue(filters); }, [filters, loadQueue]);

  const loadMore = async () => {
    const cursor = latest.current?.next;
    if (!cursor) return;
    const mine = generation.current;
    setMore('loading');
    try {
      const page = await fetchQueue(filters, cursor);
      if (mine !== generation.current || !latest.current) return;
      setLoad({ kind: 'ready', queue: withPage(latest.current, page) });
      setMore('idle');
    } catch (error) {
      if (mine === generation.current) setMore(errorCopy(error));
    }
  };

  const decide = async (clipId: string, decision: Decision, note: string) => {
    const before = latest.current;
    const original = before?.clips.find((c) => c.id === clipId);
    if (!before || !original) return;
    const index = before.clips.indexOf(original);
    const mine = generation.current;
    setSaveError(null);
    setLoad({ kind: 'ready', queue: withReview(before, clipId, decision, note, me, filters, new Date().toISOString()) });
    try {
      const saved = await reviewClip(clipId, decision, note);
      if (mine === generation.current && latest.current) setLoad({ kind: 'ready', queue: withSaved(latest.current, saved) });
    } catch (error) {
      setSaveError(`Decizia nu a fost salvată. ${errorCopy(error)}`);
      if (mine === generation.current && latest.current) setLoad({ kind: 'ready', queue: withRollback(latest.current, original, index) });
      else void loadQueue(filters);
    }
  };

  const queue = load.kind === 'ready' ? load.queue : null;
  const open = queue?.clips.find((c) => c.id === openId) ?? null;
  return (
    <div className="staff-screen">
      <Hud title="De revizuit" code={queue ? `${queue.open_count} de revizuit` : '…'} className="staff-panel">
        <div className="staff-controls">
          <div className="filters" role="group" aria-label="Afișare">
            {([['queue', 'Clipurile mele'], ['workload', 'Echipa']] as [View, string][]).map(([k, l]) => (
              <button key={k} className={view === k ? 'on' : ''} aria-pressed={view === k} onClick={() => setView(k)}>{l}</button>
            ))}
          </div>
          {view === 'queue' && (
            <>
              <div className="filters" role="group" aria-label="Stare">
                {STATUS_FILTERS.map(([k, l]) => (
                  <button key={l} className={filters.status === k ? 'on' : ''} aria-pressed={filters.status === k} onClick={() => setFilters({ ...filters, status: k })}>{l}</button>
                ))}
              </div>
              <label className="staff-select">
                <span>Festival</span>
                <select value={filters.festival ?? ''} onChange={(e) => setFilters({ ...filters, festival: (e.target.value || null) as FestivalId | null })}>
                  <option value="">Toate festivalurile</option>
                  {FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
                </select>
              </label>
            </>
          )}
        </div>
        {view === 'workload' ? <Workload /> : (
          <div className="staff-body queue-body">
            {load.kind === 'loading' && <p className="staff-note" role="status">Se încarcă clipurile…</p>}
            {load.kind === 'error' && (
              <div className="staff-note" role="alert">
                <p>Nu am putut încărca clipurile. {load.message}</p>
                <button className="btn-o" onClick={() => void loadQueue(filters)}>Încearcă din nou</button>
              </div>
            )}
            {saveError && <p className="post-error" role="alert">{saveError}</p>}
            {queue && !queue.clips.length && (
              <p className="staff-note">{filters.status === 'new' || !filters.status ? 'Niciun clip de revizuit · totul e la zi' : 'Niciun clip cu acest filtru.'}</p>
            )}
            {queue && queue.clips.length > 0 && (
              <div className="queue-split">
                <ul className="crew-list queue-list">
                  {queue.clips.map((clip) => (
                    <li key={clip.id}>
                      <button className={clip.id === openId ? 'on' : ''} aria-current={clip.id === openId} onClick={() => setOpenId(clip.id)}>
                        <b>{titleOf(clip)}</b>
                        <span>{clip.fan_label} · {FESTIVAL[clip.festival as FestivalId]?.name ?? clip.festival} · {whenOf(clip)}</span>
                        <em className={`queue-status ${statusOf(clip)}`}>{STATUS_WORD[statusOf(clip)]}</em>
                      </button>
                    </li>
                  ))}
                  {queue.next && (
                    <li className="clips-more">
                      <button className="btn-o" disabled={more === 'loading'} onClick={() => void loadMore()}>{more === 'loading' ? 'Se încarcă…' : 'Mai multe'}</button>
                      {more !== 'idle' && more !== 'loading' && <span role="alert">{more}</span>}
                    </li>
                  )}
                </ul>
                {open ? <ClipReview key={open.id} clip={open} onDecide={decide} /> : <p className="staff-note">Alege un clip din listă.</p>}
              </div>
            )}
          </div>
        )}
      </Hud>
    </div>
  );
}

function ClipReview({ clip, onDecide }: { clip: StaffClip; onDecide: (clipId: string, decision: Decision, note: string) => Promise<void> }) {
  const [note, setNote] = useState(clip.review?.note ?? '');
  const problem = noteProblem(note);
  const status = statusOf(clip);
  return (
    <section className="queue-review" aria-label={`Clipul ${titleOf(clip)}`}>
      {clip.after_url ? <BeforeAfter beforeSrc={clip.before_url ?? ''} afterSrc={clip.after_url} beforeLabel="Înainte" afterLabel="După GLOW" /> : <p className="staff-note">Clipul nu are montaj.</p>}
      <div className="queue-facts">
        <p><b>{clip.fan_label}</b> · {clip.fan_tiktok ? <>la repostare: <b>{clip.fan_tiktok}</b></> : 'fără TikTok legat: repostează fără @'}</p>
        <p>{whereOf(clip)} · {whenOf(clip)}{clip.caption && <> · „{clip.caption}”</>}</p>
        {clip.posts.map((post) => (
          <p key={post.url}><a className="lnk" href={post.url} target="_blank" rel="noopener noreferrer">Postarea pe TikTok</a>{post.latest && <> · {fmtViews(post.latest.views)} vizualizări · {fmtViews(post.latest.shares)} distribuiri {post.source === 'simulated' && <em>simulat</em>}</>}</p>
        ))}
        {clip.download_url && <a className="btn-o" href={clip.download_url} download>Descarcă</a>}
      </div>
      <div className="queue-decide">
        <p className={`queue-status ${status}`}>
          {STATUS_WORD[status]}{clip.review && <> · {clip.review.by.display_name ?? 'staff'}</>}
        </p>
        <label htmlFor="review-note">Notă (opțional)</label>
        <textarea id="review-note" value={note} rows={2} maxLength={MAX_NOTE_CHARS * 2} onChange={(e) => setNote(e.target.value)} />
        {problem && <p className="post-error" role="alert">{problem}</p>}
        <div className="crew-actions">
          <button className="btn" disabled={!!problem || status === 'approved'} onClick={() => void onDecide(clip.id, 'approved', note)}>Aprobă pentru repostare</button>
          <button className="btn-o" disabled={!!problem || status === 'rejected'} onClick={() => void onDecide(clip.id, 'rejected', note)}>Respinge</button>
        </div>
      </div>
    </section>
  );
}

type Shares = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; staff: StaffShare[] };

function Workload() {
  const [load, setLoad] = useState<Shares>({ kind: 'loading' });
  const pull = useCallback(() => {
    setLoad({ kind: 'loading' });
    fetchWorkload().then((staff) => setLoad({ kind: 'ready', staff }), (error: unknown) => setLoad({ kind: 'error', message: errorCopy(error) }));
  }, []);
  useEffect(() => { pull(); }, [pull]);
  if (load.kind === 'loading') return <p className="staff-note" role="status">Se încarcă echipa…</p>;
  if (load.kind === 'error') return <div className="staff-note" role="alert"><p>Nu am putut încărca echipa. {load.message}</p><button className="btn-o" onClick={pull}>Încearcă din nou</button></div>;
  return (
    <div className="staff-body">
      <table className="ins-table">
        <caption>Fiecare clip GLOW gata ajunge automat la colegul cu cele mai puține clipuri de revizuit.</caption>
        <thead><tr><th scope="col">Coleg</th><th scope="col">Stare</th><th scope="col" className="num">De revizuit</th><th scope="col" className="num">Revizuite</th></tr></thead>
        <tbody>
          {load.staff.map((s) => (
            <tr key={s.user_id}><th scope="row">{s.display_name ?? 'staff'}</th><td>{s.active ? 'activ' : 'inactiv'}</td><td className="num">{s.open}</td><td className="num">{s.reviewed}</td></tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
