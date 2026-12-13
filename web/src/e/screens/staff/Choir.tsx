import { useEffect, useMemo, useState } from 'react';
import { Card } from '../../../design/Card';
import { Button } from '../../../design/Button';
import { Select } from '../../../design/Select';
import { Input } from '../../../design/Input';
import { SimulatedBadge } from '../../../design/SimulatedBadge';
import { EmptyState } from '../../../design/EmptyState';
import { Badge } from '../../../design/Badge';
import './staff.css';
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
    <div className="staff-screen staff-design choir-screen">
      <Card heading="CHOIR" className="staff-panel">
        <p className="staff-count">Publicul, într-un clip · staff {mocksOn() && <SimulatedBadge />}</p>
        <div className="staff-controls">
          <Select label="Festival" value={festival} onChange={(e) => setFestival(e.target.value as FestivalId)}>{FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}</Select>
          {load.state === 'ready' && load.events.length > 0 && <Select label="Eveniment" value={eventId} onChange={(e) => setEventId(e.target.value)}>{load.events.map((event) => <option key={event.id} value={event.id}>{event.stage} · {event.night}</option>)}</Select>}
        </div>
        <div className="staff-body">
          {load.state === 'loading' && <div role="status"><EmptyState title="Se încarcă evenimentele…" /></div>}
          {load.state === 'error' && <div className="staff-note" role="alert"><EmptyState title="Nu am putut încărca evenimentele." action={<Button variant="secondary" onClick={() => setAttempt((a) => a + 1)}>Încearcă din nou</Button>}>{load.message}</EmptyState></div>}
          {load.state === 'ready' && !load.events.length && <EmptyState title="Niciun eveniment." action={<a className="ds-button ds-button--secondary" href="#/staff/events">Evenimente</a>}>Adaugă un eveniment pentru a face un clip CHOIR.</EmptyState>}
          {selected && <EventChoir key={selected.id} event={selected} />}
        </div>
      </Card>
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
      <Card className="choir-pick" heading="Același moment, din tot publicul.">
        <p>Alege partea din concert. CHOIR folosește doar telefoanele sincronizate și eligibile.</p>
        <div className="staff-controls">
          <Select label="Alege partea" value={mode} onChange={(e) => setMode(e.target.value)} disabled={starting}><option value="section">Secțiune</option><option value="time">Interval din înregistrare</option></Select>
          {mode === 'section'
            ? <Select label="Secțiune" value={section} onChange={(e) => setSection(e.target.value)} disabled={starting}>{SECTIONS.map((s) => <option value={s.id} key={s.id}>{s.name}</option>)}</Select>
            : <><Input label="De la (m:ss)" value={from} onChange={(e) => setFrom(e.target.value)} disabled={starting} /><Input label="Până la (m:ss)" value={to} onChange={(e) => setTo(e.target.value)} disabled={starting} /></>}
        </div>
        <div className="choir-coverage" role="status">
          {!ready ? <p>Înregistrarea evenimentului nu este gata. Verifică <a href="#/staff/events">Evenimente</a>.</p>
            : !part ? <p>Scrie un interval valid, cu sfârșitul după început.</p>
              : coverageError ? <p>{coverageError}</p>
                : !coverage ? <p>Verific telefoanele…</p>
                  : <><b>{coverageText(coverage)}</b>{whyNotText(coverage) && <p>{whyNotText(coverage)}</p>}</>}
        </div>
        {coverageError && <Button variant="secondary" onClick={() => setAttempt((a) => a + 1)}>Verifică din nou</Button>}
        <Button onClick={() => void start()} disabled={starting || (!working && (!ready || !part || !coverage || !canStart(coverage)))}>{starting ? 'Pornesc…' : working ? 'Urmărește clipul în lucru' : 'Fă clipul CHOIR'}</Button>
        {startError && <p role="alert">{startError}</p>}
      </Card>
      <Card className="choir-runs" heading="Clipurile CHOIR ale evenimentului">
        {listError && <div role="alert"><EmptyState title="Nu am putut încărca clipurile CHOIR." action={<Button variant="secondary" onClick={() => setAttempt((a) => a + 1)}>Reîncarcă lista</Button>}>{listError}</EmptyState></div>}
        {!runs && !listError && <div role="status"><EmptyState title="Se încarcă lista…" /></div>}
        {runs?.length === 0 && <EmptyState title="Niciun clip CHOIR încă." />}
        <ul className="ev-list">{runs?.map((run) => <li className="ev-row" key={run.id}><div className="ev-head"><div className="ev-what"><b>{runTitle(run)}</b><span>{whenOf(run)} · <Badge tone={badgeOf(run) === 'ready' ? 'success' : badgeOf(run) === 'failed' ? 'error' : 'neutral'}>{BADGE[badgeOf(run)]}</Badge></span></div><div className="ev-actions"><Button variant="secondary" onClick={() => go(choirOpenPath(event.id, run))}>{badgeOf(run) === 'ready' ? 'Vezi clipul și creditele' : 'Urmărește'}</Button>{run.download_url && badgeOf(run) === 'ready' && <a className="ds-button ds-button--secondary" href={run.download_url} download>Descarcă</a>}</div></div></li>)}</ul>
      </Card>
    </>
  );
}
