import { useCallback, useEffect, useState } from 'react';
import { Card } from '../../../design/Card';
import { Button } from '../../../design/Button';
import { Select } from '../../../design/Select';
import { Badge } from '../../../design/Badge';
import { EmptyState } from '../../../design/EmptyState';
import './staff.css';
import { FESTIVALS, type FestivalId } from '../../../shared/data';
import { codeCopy, errorCopy } from '../../../shared/errors';
import { formatClock, isInProgress, listEvents, referenceState, STATE_LABEL, type FestivalEvent } from '../../../shared/events';
import { useStore } from '../../../shared/store';
import { fmtBucharest } from '../../../shared/time';
import { EventForm } from './EventForm';
import { ReferenceUpload } from './ReferenceUpload';

type Load = { state: 'loading' } | { state: 'ready'; events: FestivalEvent[] } | { state: 'failed'; message: string };
type Editing = { event: FestivalEvent | null } | null;

const POLL_MS = 5000;

function useEvents(festival: FestivalId) {
  const [load, setLoad] = useState<Load>({ state: 'loading' });
  const [version, setVersion] = useState(0);
  useEffect(() => { setLoad({ state: 'loading' }); }, [festival]);
  useEffect(() => {
    let active = true;
    listEvents(festival)
      .then((events) => { if (active) setLoad({ state: 'ready', events }); })
      .catch((error: unknown) => { if (active) setLoad({ state: 'failed', message: errorCopy(error) }); });
    return () => { active = false; };
  }, [festival, version]);
  const reload = useCallback(() => setVersion((v) => v + 1), []);
  return { load, reload };
}

/** Evenimente (staff): every event of a festival with its reference recording, which fans need before they can upload. */
export function Events() {
  const [festival, setFestival] = useState<FestivalId>(useStore((s) => s.festival));
  const [editing, setEditing] = useState<Editing>(null);
  const { load, reload } = useEvents(festival);
  const anyInProgress = load.state === 'ready' && load.events.some(isInProgress);

  useEffect(() => {
    if (!anyInProgress) return;
    const id = window.setInterval(reload, POLL_MS);
    return () => window.clearInterval(id);
  }, [anyInProgress, reload]);

  const saved = () => { setEditing(null); reload(); };

  return (
    <div className="staff-screen staff-design">
      <Card heading="Evenimente" className="staff-panel">
        <p className="staff-count">Înregistrări de referință · staff</p>
        <div className="staff-controls">
          <Select label="Festival" value={festival} onChange={(e) => { setFestival(e.target.value as FestivalId); setEditing(null); }}>
            {FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </Select>
          <Button variant="secondary" onClick={() => setEditing({ event: null })} disabled={editing !== null}>+ Eveniment nou</Button>
        </div>
        <div className="staff-body">
          {editing && <EventForm festival={festival} event={editing.event} onSaved={saved} onCancel={() => setEditing(null)} />}
          {load.state === 'loading' && <div role="status"><EmptyState title="Se încarcă…" /></div>}
          {load.state === 'failed' && (
            <div className="staff-note" role="alert">
              <EmptyState title="Nu am putut încărca evenimentele." action={<Button variant="secondary" onClick={reload}>Încearcă din nou</Button>}>{load.message}</EmptyState>
            </div>
          )}
          {load.state === 'ready' && load.events.length === 0 && <EmptyState title="Niciun eveniment pentru festivalul ăsta.">Creează primul cu „Eveniment nou”.</EmptyState>}
          {load.state === 'ready' && load.events.length > 0 && (
            <ul className="ev-list">
              {load.events.map((e) => <EventRow key={e.id} event={e} onEdit={() => setEditing({ event: e })} onUploaded={reload} />)}
            </ul>
          )}
        </div>
      </Card>
    </div>
  );
}

function referenceDetail(event: FestivalEvent): string {
  const ref = event.reference;
  if (!ref) return 'Fanii nu pot încărca clipuri de aici până nu e gata înregistrarea.';
  if (ref.status === 'uploading') return 'Fișierul se încarcă.';
  if (ref.status === 'processing') return 'GLOW verifică sunetul și pregătește sincronizarea · se actualizează la 5 s.';
  if (ref.status === 'failed') return `Motiv: ${codeCopy(ref.error) ?? ref.error ?? 'necunoscut'}`;
  const what = ref.kind === 'video' ? 'video · e și camera de scenă' : 'doar audio · fără camere oficiale în montaje';
  const length = ref.duration_s ? ` · ${formatClock(ref.duration_s)}` : '';
  const took = ref.processing_s !== null ? ` · procesată în ${ref.processing_s} s` : '';
  return `${what}${length}${took}. Fanii pot încărca clipuri.`;
}

function EventRow({ event, onEdit, onUploaded }: { event: FestivalEvent; onEdit: () => void; onUploaded: () => void }) {
  const [uploading, setUploading] = useState(false);
  const [confirmReplace, setConfirmReplace] = useState(false);
  const state = referenceState(event);
  const done = () => { setUploading(false); onUploaded(); };

  return (
    <li className="ev-row">
      <div className="ev-head">
        <div className="ev-what">
          <b>{event.stage} · {event.night}</b>
          <span>{fmtBucharest(event.starts_at)} – {fmtBucharest(event.ends_at)} · ora României</span>
          {event.sets.length > 0 && <span>{event.sets.map((s) => s.song ? `${s.artist} («${s.song}»)` : s.artist).join(' · ')}</span>}
        </div>
        <Badge tone={state === 'ready' ? 'success' : state === 'failed' ? 'error' : state === 'none' ? 'neutral' : 'warning'}>{STATE_LABEL[state]}</Badge>
      </div>
      <p className="ev-detail">{referenceDetail(event)}</p>
      {!uploading && !confirmReplace && (
        <div className="ev-actions">
          <Button variant="secondary" onClick={onEdit}>Editează</Button>
          {(state === 'none' || state === 'failed') && <Button variant="secondary" onClick={() => setUploading(true)}>{state === 'failed' ? 'Încarcă din nou' : 'Încarcă înregistrarea'}</Button>}
          {state === 'ready' && <Button variant="secondary" onClick={() => setConfirmReplace(true)}>Înlocuiește înregistrarea</Button>}
        </div>
      )}
      {confirmReplace && (
        <div className="ev-confirm" role="alertdialog" aria-label="Înlocuiești înregistrarea?">
          <p>
            Înlocuiești înregistrarea? Clipurile deja montate își păstrează rezultatul. Clipurile noi ale fanilor vor folosi
            noua înregistrare după ce e gata.
          </p>
          <div className="ev-actions">
            <Button variant="secondary" onClick={() => { setConfirmReplace(false); setUploading(true); }}>Da, înlocuiește</Button>
            <Button variant="secondary" onClick={() => setConfirmReplace(false)}>Renunță</Button>
          </div>
        </div>
      )}
      {uploading && <ReferenceUpload event={event} onDone={done} onCancel={() => setUploading(false)} />}
    </li>
  );
}
