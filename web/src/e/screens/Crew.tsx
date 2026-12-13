import { useCallback, useEffect, useState, type FormEvent } from 'react';
import { Hud } from '../App';
import { FESTIVAL, FESTIVALS, type FestivalId } from '../../shared/data';
import { errorCopy } from '../../shared/errors';
import { go } from '../../shared/router';
import { useStore } from '../../shared/store';
import { CrewVideos } from './CrewGroup';
import { IDLE_POLL_MS } from '../../shared/crewClips';
import {
  createCrew, fetchCrews, inviteLink, leaveCrew, leaveWarning, MAX_NAME_CHARS, nameProblem, normalizeCode, shareInvite,
  type Crew as CrewData, type ShareOutcome,
} from '../../shared/crews';

type List = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; crews: CrewData[] };
type Panel = 'none' | 'create' | 'code';

/** My crews (US-08): create one, share its invite, join with a code, leave; inside one, its videos (US-09). */
export function Crew({ crewId }: { crewId?: string }) {
  const [list, setList] = useState<List>({ kind: 'loading' });
  const [panel, setPanel] = useState<Panel>('none');

  const load = useCallback(async () => {
    setList({ kind: 'loading' });
    try {
      setList({ kind: 'ready', crews: await fetchCrews() });
    } catch (error) {
      setList({ kind: 'error', message: errorCopy(error) });
    }
  }, []);
  useEffect(() => { void load(); }, [load]);
  // a friend who joins shows up without a reload: while a crew is open, the list is read again quietly, as often as
  // the crew's idle timeline (CrewGroup); a late answer after leaving the crew is dropped
  useEffect(() => {
    if (!crewId) return;
    let active = true;
    const timer = window.setInterval(() => {
      if (document.visibilityState !== 'visible') return;
      fetchCrews().then((crews) => { if (active) setList((l) => (l.kind === 'ready' ? { kind: 'ready', crews } : l)); }, () => {});
    }, IDLE_POLL_MS);
    return () => { active = false; window.clearInterval(timer); };
  }, [crewId]);

  const created = (crew: CrewData) => {
    setList((l) => (l.kind === 'ready' ? { kind: 'ready', crews: [crew, ...l.crews] } : l));
    setPanel('none');
    go(`/crew/${crew.id}`);
  };
  const left = (id: string) => {
    setList((l) => (l.kind === 'ready' ? { kind: 'ready', crews: l.crews.filter((c) => c.id !== id) } : l));
    go('/crew');
  };

  const crews = list.kind === 'ready' ? list.crews : [];
  const open = crews.find((c) => c.id === crewId) ?? null;
  return (
    <div className="crew">
      <div className="orbit-note">
        <span className="kicker">Crew-urile mele</span>
        <h1 className="title-l">Filmați împreună, ieșiți împreună.</h1>
        <p>Un crew adună videoclipurile prietenilor din aceeași seară, ca CREW să facă din ele un singur clip.</p>
      </div>
      <Hud title="Crew-urile mele" code={list.kind === 'ready' ? `${crews.length}` : '…'} className="crew-panel">
        <div className="crew-actions">
          <button className="btn" aria-expanded={panel === 'create'} onClick={() => setPanel(panel === 'create' ? 'none' : 'create')}>Crew nou</button>
          <button className="btn-o" aria-expanded={panel === 'code'} onClick={() => setPanel(panel === 'code' ? 'none' : 'code')}>Am un cod</button>
        </div>
        {panel === 'create' && <CreateForm onCreated={created} />}
        {panel === 'code' && <CodeForm />}
        {list.kind === 'loading' && <p className="clips-state" role="status">Se încarcă crew-urile…</p>}
        {list.kind === 'error' && (
          <div className="clips-state" role="alert">
            <p>Nu am putut încărca crew-urile. {list.message}</p>
            <button className="btn-o" onClick={() => void load()}>Încearcă din nou</button>
          </div>
        )}
        {list.kind === 'ready' && !crews.length && (
          <p className="crew-empty">Încă nu ești în niciun crew. Fă unul și trimite invitația prietenilor, sau intră cu codul primit de la ei.</p>
        )}
        {crewId && list.kind === 'ready' && !open && <p className="crew-empty" role="alert">Nu ești în acest crew.</p>}
        <ul className="crew-list">
          {crews.map((crew) => (
            <li key={crew.id}>
              <button className={crew.id === crewId ? 'on' : ''} aria-current={crew.id === crewId} onClick={() => go(`/crew/${crew.id}`)}>
                <b>{crew.name}</b><span>{FESTIVAL[crew.festival]?.name ?? crew.festival} · {crew.members.length}/{crew.member_limit} membri</span>
              </button>
            </li>
          ))}
        </ul>
      </Hud>
      {open && <CrewDetail key={open.id} crew={open} onLeft={() => left(open.id)} />}
    </div>
  );
}

function CreateForm({ onCreated }: { onCreated: (crew: CrewData) => void }) {
  const current = useStore((s) => s.festival);
  const [name, setName] = useState('');
  const [festival, setFestival] = useState<FestivalId>(current);
  const [state, setState] = useState<'idle' | 'sending' | string>('idle');
  const problem = nameProblem(name);
  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (problem) return setState(problem);
    setState('sending');
    try {
      onCreated(await createCrew(name, festival));
    } catch (error) {
      setState(errorCopy(error));
    }
  };
  return (
    <form className="crew-form" onSubmit={(e) => void submit(e)}>
      <label htmlFor="crew-name">Numele crew-ului</label>
      <input id="crew-name" value={name} maxLength={MAX_NAME_CHARS * 2} placeholder="Gașca de la gard" onChange={(e) => { setName(e.target.value); setState('idle'); }} />
      <label htmlFor="crew-festival">Festivalul</label>
      <select id="crew-festival" className="up-select" value={festival} onChange={(e) => setFestival(e.target.value as FestivalId)}>
        {FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
      </select>
      <button className="btn" type="submit" disabled={state === 'sending'}>{state === 'sending' ? 'Se creează…' : 'Creează crew-ul'}</button>
      {state !== 'idle' && state !== 'sending' && <p className="crew-error" role="alert">{state}</p>}
    </form>
  );
}

function CodeForm() {
  const [code, setCode] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const submit = (e: FormEvent) => {
    e.preventDefault();
    const normalized = normalizeCode(code);
    if (!normalized) return setProblem('Codul nu e valid.');
    go(`/join/${normalized}`);
  };
  return (
    <form className="crew-form" onSubmit={submit}>
      <label htmlFor="crew-code">Codul de invitație</label>
      <input id="crew-code" value={code} placeholder="K7Q2-9MZD" autoCapitalize="characters" autoComplete="off" onChange={(e) => { setCode(e.target.value); setProblem(null); }} />
      <button className="btn" type="submit">Mai departe</button>
      {problem && <p className="crew-error" role="alert">{problem}</p>}
    </form>
  );
}

const SHARED: Record<ShareOutcome, string | null> = { shared: 'Invitația a fost trimisă.', copied: 'Linkul a fost copiat.', cancelled: null, manual: 'Copiază linkul de mai jos și trimite-l.' };

function CrewDetail({ crew, onLeft }: { crew: CrewData; onLeft: () => void }) {
  const user = useStore((s) => s.user);
  const [shared, setShared] = useState<ShareOutcome | null>(null);
  const [leaving, setLeaving] = useState<'idle' | 'confirm' | 'sending' | string>('idle');
  const leave = async () => {
    setLeaving('sending');
    try {
      await leaveCrew(crew.id);
      onLeft();
    } catch (error) {
      setLeaving(errorCopy(error));
    }
  };
  return (
    <Hud title={crew.name} code={`${crew.members.length}/${crew.member_limit}`} className="crew-detail">
      <div className="crew-invite">
        <span>Codul crew-ului</span>
        <b>{crew.invite_code}</b>
        <button className="btn" onClick={() => void shareInvite(crew).then(setShared)}>Trimite invitația</button>
        {shared && SHARED[shared] && <p role="status">{SHARED[shared]}</p>}
        {shared === 'manual' && <input className="crew-link" readOnly value={inviteLink(crew)} aria-label="Linkul de invitație" onFocus={(e) => e.target.select()} />}
      </div>
      <ul className="crew-members" aria-label="Membri">
        {crew.members.map((member) => (
          <li key={member.user_id}>{member.display_name}{member.user_id === user?.id && ' (tu)'}{member.is_owner && <em>proprietar</em>}</li>
        ))}
      </ul>
      <CrewVideos crewId={crew.id} />
      {leaving === 'idle' && <button className="lnk" onClick={() => setLeaving('confirm')}>Ieși din crew</button>}
      {leaving !== 'idle' && (
        <div className="crew-leave" role="alertdialog" aria-label="Ieși din crew">
          <p>{user ? leaveWarning(crew, user.id) : ''}</p>
          <button className="btn-o" disabled={leaving === 'sending'} onClick={() => void leave()}>{leaving === 'sending' ? 'Se iese…' : 'Da, ies din crew'}</button>
          <button className="lnk" onClick={() => setLeaving('idle')}>Rămân</button>
          {leaving !== 'confirm' && leaving !== 'sending' && <p className="crew-error" role="alert">{leaving}</p>}
        </div>
      )}
    </Hud>
  );
}
