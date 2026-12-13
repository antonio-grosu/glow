import { useCallback, useEffect, useRef, useState } from 'react';
import { Card } from '../../../design/Card';
import { Button } from '../../../design/Button';
import { Select } from '../../../design/Select';
import { Badge } from '../../../design/Badge';
import { Table } from '../../../design/Table';
import { EmptyState } from '../../../design/EmptyState';
import { SimulatedBadge } from '../../../design/SimulatedBadge';
import './staff.css';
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
    <div className="staff-screen staff-design">
      <Card heading="De revizuit" className="staff-panel">
        {queue && <p className="staff-count"><span className="ds-num">{queue.open_count}</span> de revizuit</p>}
        <div className="staff-controls">
          <div className="staff-filters" role="group" aria-label="Afișare">
            {([['queue', 'Clipurile mele'], ['workload', 'Echipa']] as [View, string][]).map(([k, l]) => (
              <Button key={k} variant="secondary" aria-pressed={view === k} onClick={() => setView(k)}>{l}</Button>
            ))}
          </div>
          {view === 'queue' && (
            <>
              <div className="staff-filters" role="group" aria-label="Stare">
                {STATUS_FILTERS.map(([k, l]) => (
                  <Button key={l} variant="secondary" aria-pressed={filters.status === k} onClick={() => setFilters({ ...filters, status: k })}>{l}</Button>
                ))}
              </div>
              <Select label="Festival" value={filters.festival ?? ''} onChange={(e) => setFilters({ ...filters, festival: (e.target.value || null) as FestivalId | null })}>
                <option value="">Toate festivalurile</option>
                {FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
              </Select>
            </>
          )}
        </div>
        {view === 'workload' ? <Workload /> : (
          <div className="staff-body queue-body">
            {load.kind === 'loading' && <div role="status"><EmptyState title="Se încarcă clipurile…" /></div>}
            {load.kind === 'error' && (
              <div className="staff-note" role="alert">
                <EmptyState title="Nu am putut încărca clipurile." action={<Button variant="secondary" onClick={() => void loadQueue(filters)}>Încearcă din nou</Button>}>{load.message}</EmptyState>
              </div>
            )}
            {saveError && <p className="post-error" role="alert">{saveError}</p>}
            {queue && !queue.clips.length && (
              <EmptyState title={filters.status === 'new' || !filters.status ? 'Niciun clip de revizuit · totul e la zi' : 'Niciun clip cu acest filtru.'} />
            )}
            {queue && queue.clips.length > 0 && (
              <div className="queue-split">
                <ul className="queue-list">
                  {queue.clips.map((clip) => (
                    <li key={clip.id}>
                      <button className={clip.id === openId ? 'on' : ''} aria-current={clip.id === openId} onClick={() => setOpenId(clip.id)}>
                        <b>{titleOf(clip)}</b>
                        <span>{clip.fan_label} · {FESTIVAL[clip.festival as FestivalId]?.name ?? clip.festival} · {whenOf(clip)}</span>
                        <Badge tone={statusOf(clip) === 'approved' ? 'success' : statusOf(clip) === 'rejected' ? 'error' : 'neutral'}>{STATUS_WORD[statusOf(clip)]}</Badge>
                      </button>
                    </li>
                  ))}
                  {queue.next && (
                    <li className="clips-more">
                      <Button variant="secondary" disabled={more === 'loading'} onClick={() => void loadMore()}>{more === 'loading' ? 'Se încarcă…' : 'Mai multe'}</Button>
                      {more !== 'idle' && more !== 'loading' && <span role="alert">{more}</span>}
                    </li>
                  )}
                </ul>
                {open ? <ClipReview key={open.id} clip={open} onDecide={decide} /> : <EmptyState title="Alege un clip din listă." />}
              </div>
            )}
          </div>
        )}
      </Card>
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
          <p key={post.url}><a className="lnk" href={post.url} target="_blank" rel="noopener noreferrer">Postarea pe TikTok</a>{post.latest && <> · <span className="ds-num">{fmtViews(post.latest.views)}</span> vizualizări · <span className="ds-num">{fmtViews(post.latest.shares)}</span> distribuiri {post.source === 'simulated' && <SimulatedBadge />}</>}</p>
        ))}
        {clip.download_url && <a className="ds-button ds-button--secondary" href={clip.download_url} download>Descarcă</a>}
      </div>
      <div className="queue-decide">
        <p><Badge tone={status === 'approved' ? 'success' : status === 'rejected' ? 'error' : 'neutral'}>
          {STATUS_WORD[status]}</Badge>{clip.review && <> · {clip.review.by.display_name ?? 'staff'}</>}
        </p>
        <label htmlFor="review-note">Notă (opțional)</label>
        <textarea className="ds-input" id="review-note" value={note} rows={2} maxLength={MAX_NOTE_CHARS * 2} onChange={(e) => setNote(e.target.value)} />
        {problem && <p className="post-error" role="alert">{problem}</p>}
        <div className="crew-actions">
          <Button disabled={!!problem || status === 'approved'} onClick={() => void onDecide(clip.id, 'approved', note)}>Aprobă pentru repostare</Button>
          <Button variant="secondary" disabled={!!problem || status === 'rejected'} onClick={() => void onDecide(clip.id, 'rejected', note)}>Respinge</Button>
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
  if (load.kind === 'loading') return <div role="status"><EmptyState title="Se încarcă echipa…" /></div>;
  if (load.kind === 'error') return <div className="staff-note" role="alert"><EmptyState title="Nu am putut încărca echipa." action={<Button variant="secondary" onClick={pull}>Încearcă din nou</Button>}>{load.message}</EmptyState></div>;
  if (!load.staff.length) return <EmptyState title="Niciun coleg în echipă." />;
  return (
    <div className="staff-body">
      <Table caption="Fiecare clip GLOW gata ajunge automat la colegul cu cele mai puține clipuri de revizuit.">
        <thead><tr><th scope="col">Coleg</th><th scope="col">Stare</th><th scope="col" className="ds-num">De revizuit</th><th scope="col" className="ds-num">Revizuite</th></tr></thead>
        <tbody>
          {load.staff.map((s) => (
            <tr key={s.user_id}><th scope="row">{s.display_name ?? 'staff'}</th><td>{s.active ? 'activ' : 'inactiv'}</td><td className="ds-num">{s.open}</td><td className="ds-num">{s.reviewed}</td></tr>
          ))}
        </tbody>
      </Table>
    </div>
  );
}
