import { useCallback, useEffect, useState } from 'react';
import { Hud } from '../../App';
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
    <div className="staff-screen">
      <Hud title="Evenimente" code="înregistrări de referință · staff" className="staff-panel">
        <div className="staff-controls">
          <label className="staff-select">
            <span>Festival</span>
            <select value={festival} onChange={(e) => { setFestival(e.target.value as FestivalId); setEditing(null); }}>
              {FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
          </label>
          <button className="btn-o" onClick={() => setEditing({ event: null })} disabled={editing !== null}>+ Eveniment nou</button>
        </div>
        <div className="staff-body">
          {editing && <EventForm festival={festival} event={editing.event} onSaved={saved} onCancel={() => setEditing(null)} />}
          {load.state === 'loading' && <p className="staff-note" role="status">Se încarcă…</p>}
          {load.state === 'failed' && (
            <div className="staff-note" role="alert">
              <p>{load.message}</p>
              <button className="btn-o" onClick={reload}>Încearcă din nou</button>
            </div>
          )}
          {load.state === 'ready' && load.events.length === 0 && <p className="staff-note">Niciun eveniment pentru festivalul ăsta. Creează primul cu „Eveniment nou”.</p>}
          {load.state === 'ready' && load.events.length > 0 && (
            <ul className="ev-list">
              {load.events.map((e) => <EventRow key={e.id} event={e} onEdit={() => setEditing({ event: e })} onUploaded={reload} />)}
            </ul>
          )}
        </div>
      </Hud>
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
        <span className={`ev-state ev-${state}`}>{STATE_LABEL[state]}</span>
      </div>
      <p className="ev-detail">{referenceDetail(event)}</p>
      {!uploading && !confirmReplace && (
        <div className="ev-actions">
          <button className="btn-o" onClick={onEdit}>Editează</button>
          {(state === 'none' || state === 'failed') && <button className="btn-o" onClick={() => setUploading(true)}>{state === 'failed' ? 'Încarcă din nou' : 'Încarcă înregistrarea'}</button>}
          {state === 'ready' && <button className="btn-o" onClick={() => setConfirmReplace(true)}>Înlocuiește înregistrarea</button>}
        </div>
      )}
      {confirmReplace && (
        <div className="ev-confirm" role="alertdialog" aria-label="Înlocuiești înregistrarea?">
          <p>
            Înlocuiești înregistrarea? Clipurile deja montate își păstrează rezultatul. Clipurile noi ale fanilor vor folosi
            noua înregistrare după ce e gata.
          </p>
          <div className="ev-actions">
            <button className="btn-o" onClick={() => { setConfirmReplace(false); setUploading(true); }}>Da, înlocuiește</button>
            <button className="btn-o" onClick={() => setConfirmReplace(false)}>Renunță</button>
          </div>
        </div>
      )}
      {uploading && <ReferenceUpload event={event} onDone={done} onCancel={() => setUploading(false)} />}
    </li>
  );
}
