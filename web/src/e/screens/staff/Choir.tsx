import { useEffect, useMemo, useState } from 'react';
import { Hud } from '../../App';
import { mocksOn } from '../../../shared/api';
import { BADGE, badgeOf, whenOf } from '../../../shared/clips';
import { canStart, choirOpenPath, choirRunPath, choirRunToFollow, coverageText, fetchChoirRuns, fetchCoverage, POLL_MS, runInProgress, runTitle, SECTIONS, whyNotText, type ChoirPart, type ChoirRun, type Coverage } from '../../../shared/choir';
import { FESTIVALS, type FestivalId } from '../../../shared/data';
import { errorCopy } from '../../../shared/errors';
import { listEvents, parseClock, type FestivalEvent } from '../../../shared/events';
import { go, hashQuery } from '../../../shared/router';
import { useStore } from '../../../shared/store';

type EventsLoad = { state: 'loading' } | { state: 'ready'; events: FestivalEvent[] } | { state: 'error'; message: string };

export function Choir() {
  const currentFestival = useStore((s) => s.festival);
  const [festival, setFestival] = useState<FestivalId>(() => {
    const requested = hashQuery(location.hash).get('festival');
    return FESTIVALS.find((festival) => festival.id === requested)?.id ?? currentFestival;
  });
  const [eventId, setEventId] = useState(() => hashQuery(location.hash).get('event') ?? '');
  const [load, setLoad] = useState<EventsLoad>({ state: 'loading' });
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setLoad({ state: 'loading' });
    listEvents(festival).then(
      (events) => {
        if (!active) return;
        setLoad({ state: 'ready', events });
        setEventId((id) => events.some((event) => event.id === id) ? id : events.find((event) => event.reference?.status === 'ready')?.id ?? events[0]?.id ?? '');
      },
      (error: unknown) => { if (active) setLoad({ state: 'error', message: errorCopy(error) }); },
    );
    return () => { active = false; };
  }, [festival, attempt]);
  const selected = load.state === 'ready' ? load.events.find((event) => event.id === eventId) : null;
  return (
    <div className="staff-screen choir-screen">
      <Hud title="CHOIR" code={mocksOn() ? 'SIMULAT · staff' : 'publicul, într-un clip · staff'} className="staff-panel">
        <div className="staff-controls">
          <label className="staff-select"><span>Festival</span><select value={festival} onChange={(e) => setFestival(e.target.value as FestivalId)}>{FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</select></label>
          {load.state === 'ready' && load.events.length > 0 && <label className="staff-select"><span>Eveniment</span><select value={eventId} onChange={(e) => setEventId(e.target.value)}>{load.events.map((event) => <option key={event.id} value={event.id}>{event.stage} · {event.night}</option>)}</select></label>}
        </div>
        <div className="staff-body">
          {load.state === 'loading' && <p className="staff-note" role="status">Se încarcă evenimentele…</p>}
          {load.state === 'error' && <div className="staff-note" role="alert"><p>{load.message}</p><button className="btn-o" onClick={() => setAttempt((a) => a + 1)}>Încearcă din nou</button></div>}
          {load.state === 'ready' && !load.events.length && <p className="staff-note">Niciun eveniment. Adaugă unul în <a href="#/staff/events">Evenimente</a>.</p>}
          {selected && <EventChoir key={selected.id} event={selected} />}
        </div>
      </Hud>
    </div>
  );
}

function EventChoir({ event }: { event: FestivalEvent }) {
  const [mode, setMode] = useState('section');
  const [section, setSection] = useState('chorus');
  const [from, setFrom] = useState('0:14');
  const [to, setTo] = useState('0:20');
  const [coverage, setCoverage] = useState<Coverage | null>(null);
  const [coverageError, setCoverageError] = useState<string | null>(null);
  const [runs, setRuns] = useState<ChoirRun[] | null>(null);
  const [listError, setListError] = useState<string | null>(null);
  const [startError, setStartError] = useState<string | null>(null);
  const [starting, setStarting] = useState(false);
  const [attempt, setAttempt] = useState(0);
  const ready = event.reference?.status === 'ready';
  const part = useMemo<ChoirPart | null>(() => {
    if (mode === 'section') return { section };
    const fromS = parseClock(from), toS = parseClock(to);
    return fromS !== null && toS !== null && toS > fromS ? { from_s: fromS, to_s: toS } : null;
  }, [mode, section, from, to]);
  useEffect(() => {
    let active = true;
    let pending = false;
    setCoverage(null); setCoverageError(null); setStartError(null);
    if (!part || !ready) return;
    const read = async () => {
      if (pending) return;
      pending = true;
      try {
        const answer = await fetchCoverage(event.id, part);
        if (active) { setCoverage(answer); setCoverageError(null); }
      } catch (error) {
        if (active) { setCoverage(null); setCoverageError(errorCopy(error)); }
      } finally { pending = false; }
    };
    void read();
    const timer = window.setInterval(read, POLL_MS);
    return () => { active = false; window.clearInterval(timer); };
  }, [event.id, part, ready, attempt]);
  useEffect(() => {
    let active = true;
    let pending = false;
    const read = async () => {
      if (pending) return;
      pending = true;
      try {
        const answer = await fetchChoirRuns(event.id);
        if (active) { setRuns(answer); setListError(null); }
      } catch (error) { if (active) setListError(errorCopy(error)); }
      finally { pending = false; }
    };
    void read();
    const timer = window.setInterval(read, POLL_MS);
    return () => { active = false; window.clearInterval(timer); };
  }, [event.id, attempt]);
  const working = runInProgress(runs ?? []);
  const start = async () => {
    if (starting) return;
    if (working) return go(choirRunPath('studio', working.id, event.id));
    if (!part) return;
    setStarting(true); setStartError(null);
    try { go(choirRunPath('studio', await choirRunToFollow(event.id, part), event.id)); }
    catch (error) { setStartError(errorCopy(error)); }
    finally { setStarting(false); }
  };
  return (
    <>
      <div className="choir-pick">
        <h2 className="title-m">Același moment, din tot publicul.</h2>
        <p>Alege partea din concert. CHOIR folosește doar telefoanele sincronizate și eligibile.</p>
        <div className="staff-controls">
          <label className="staff-select"><span>Alege partea</span><select value={mode} onChange={(e) => setMode(e.target.value)} disabled={starting}><option value="section">Secțiune</option><option value="time">Interval din înregistrare</option></select></label>
          {mode === 'section'
            ? <label className="staff-select"><span>Secțiune</span><select value={section} onChange={(e) => setSection(e.target.value)} disabled={starting}>{SECTIONS.map((s) => <option value={s.id} key={s.id}>{s.name}</option>)}</select></label>
            : <><label className="staff-select"><span>De la (m:ss)</span><input value={from} onChange={(e) => setFrom(e.target.value)} disabled={starting} /></label><label className="staff-select"><span>Până la (m:ss)</span><input value={to} onChange={(e) => setTo(e.target.value)} disabled={starting} /></label></>}
        </div>
        <div className="choir-coverage" role="status">
          {!ready ? <p>Înregistrarea evenimentului nu este gata. Verifică <a href="#/staff/events">Evenimente</a>.</p>
            : !part ? <p>Scrie un interval valid, cu sfârșitul după început.</p>
              : coverageError ? <p>{coverageError}</p>
                : !coverage ? <p>Verific telefoanele…</p>
                  : <><b>{coverageText(coverage)}</b>{whyNotText(coverage) && <p>{whyNotText(coverage)}</p>}</>}
        </div>
        {coverageError && <button className="btn-o" onClick={() => setAttempt((a) => a + 1)}>Verifică din nou</button>}
        <button className="btn" onClick={() => void start()} disabled={starting || (!working && (!ready || !part || !coverage || !canStart(coverage)))}>{starting ? 'Pornesc…' : working ? 'Urmărește clipul în lucru' : 'Fă clipul CHOIR'}</button>
        {startError && <p role="alert">{startError}</p>}
      </div>
      <section className="choir-runs" aria-label="Clipurile CHOIR ale evenimentului">
        <h3>Clipurile CHOIR ale evenimentului</h3>
        {listError && <div role="alert"><p>{listError}</p><button className="btn-o" onClick={() => setAttempt((a) => a + 1)}>Reîncarcă lista</button></div>}
        {!runs && !listError && <p role="status">Se încarcă lista…</p>}
        {runs?.length === 0 && <p>Niciun clip CHOIR încă.</p>}
        <ul className="ev-list">{runs?.map((run) => <li className="ev-row" key={run.id}><div className="ev-head"><div className="ev-what"><b>{runTitle(run)}</b><span>{whenOf(run)} · {BADGE[badgeOf(run)]}</span></div><div className="ev-actions"><button className="btn-o" onClick={() => go(choirOpenPath(event.id, run))}>{badgeOf(run) === 'ready' ? 'Vezi clipul și creditele' : 'Urmărește'}</button>{run.download_url && badgeOf(run) === 'ready' && <a className="btn-o" href={run.download_url} download>Descarcă</a>}</div></div></li>)}</ul>
      </section>
    </>
  );
}
