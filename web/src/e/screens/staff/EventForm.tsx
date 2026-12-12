import { useState, type FormEvent, type ReactNode } from 'react';
import { FESTIVALS, type FestivalId } from '../../../shared/data';
import { errorCopy } from '../../../shared/errors';
import { checkDraft, draftOf, emptyDraft, saveEvent, type DraftErrors, type EventDraft, type FestivalEvent, type SetDraft } from '../../../shared/events';

const NEW_SET: SetDraft = { artist: '', song: '', from: '', to: '' };

function Field({ label, error, children }: { label: string; error?: string; children: ReactNode }) {
  return (
    <label className="ev-field">
      <span>{label}</span>
      {children}
      {error && <em className="ev-error">{error}</em>}
    </label>
  );
}

export function EventForm({ festival, event, onSaved, onCancel }: { festival: FestivalId; event: FestivalEvent | null; onSaved: () => void; onCancel: () => void }) {
  const [draft, setDraft] = useState<EventDraft>(() => (event ? draftOf(event) : emptyDraft(festival)));
  const [errors, setErrors] = useState<DraftErrors>({});
  const [serverError, setServerError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  const change = (patch: Partial<EventDraft>) => { setServerError(null); setDraft((d) => ({ ...d, ...patch })); };
  const changeSet = (i: number, patch: Partial<SetDraft>) => change({ sets: draft.sets.map((s, j) => (j === i ? { ...s, ...patch } : s)) });

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const checked = checkDraft(draft);
    if ('errors' in checked) return setErrors(checked.errors);
    setErrors({});
    setServerError(null);
    setSaving(true);
    try {
      await saveEvent(checked.input, event?.id);
      onSaved();
    } catch (error) {
      setServerError(errorCopy(error));
      setSaving(false);
    }
  };

  return (
    <form className="ev-form" onSubmit={submit} noValidate>
      <h2>{event ? `Editează · ${event.stage} · ${event.night}` : 'Eveniment nou'}</h2>
      <div className="ev-grid">
        <Field label="Festival">
          <select value={draft.festival} onChange={(e) => change({ festival: e.target.value as FestivalId })}>
            {FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </select>
        </Field>
        <Field label="Scena" error={errors.stage}>
          <input value={draft.stage} onChange={(e) => change({ stage: e.target.value })} placeholder="Main Stage" aria-invalid={!!errors.stage} />
        </Field>
        <Field label="Noaptea" error={errors.night}>
          <input value={draft.night} onChange={(e) => change({ night: e.target.value })} placeholder="Noaptea 4" aria-invalid={!!errors.night} />
        </Field>
        <Field label="Începe (ora României)" error={errors.startsAt}>
          <input type="datetime-local" value={draft.startsAt} onChange={(e) => change({ startsAt: e.target.value })} aria-invalid={!!errors.startsAt} />
        </Field>
        <Field label="Se termină (ora României)" error={errors.endsAt}>
          <input type="datetime-local" value={draft.endsAt} onChange={(e) => change({ endsAt: e.target.value })} aria-invalid={!!errors.endsAt} />
        </Field>
      </div>
      <fieldset className="ev-sets">
        <legend>Setlist (opțional) · artistul și când cântă în înregistrare</legend>
        {draft.sets.map((set, i) => (
          <div className="ev-set" key={i}>
            <Field label="Artist" error={errors[`sets.${i}.artist`]}>
              <input value={set.artist} onChange={(e) => changeSet(i, { artist: e.target.value })} aria-invalid={!!errors[`sets.${i}.artist`]} />
            </Field>
            <Field label="Piesă (opțional)">
              <input value={set.song} onChange={(e) => changeSet(i, { song: e.target.value })} />
            </Field>
            <Field label="De la (h:mm:ss)" error={errors[`sets.${i}.from`]}>
              <input value={set.from} onChange={(e) => changeSet(i, { from: e.target.value })} placeholder="1:02:14" inputMode="numeric" aria-invalid={!!errors[`sets.${i}.from`]} />
            </Field>
            <Field label="Până la (h:mm:ss)" error={errors[`sets.${i}.to`]}>
              <input value={set.to} onChange={(e) => changeSet(i, { to: e.target.value })} placeholder="1:58:00" inputMode="numeric" aria-invalid={!!errors[`sets.${i}.to`]} />
            </Field>
            <button type="button" className="lnk" onClick={() => change({ sets: draft.sets.filter((_, j) => j !== i) })}>Șterge</button>
          </div>
        ))}
        <button type="button" className="btn-o" onClick={() => change({ sets: [...draft.sets, NEW_SET] })}>+ Set</button>
      </fieldset>
      {serverError && <p className="ev-error" role="alert">{serverError}</p>}
      <div className="ev-actions">
        <button type="submit" className="btn-o" disabled={saving}>{saving ? 'Se salvează…' : 'Salvează evenimentul'}</button>
        <button type="button" className="btn-o" onClick={onCancel}>Renunță</button>
      </div>
    </form>
  );
}
