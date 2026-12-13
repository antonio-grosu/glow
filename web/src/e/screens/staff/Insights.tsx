import { useEffect, useState } from 'react';
import { Hud } from '../../App';
import { AGENT, FESTIVAL, FESTIVALS, type FestivalId } from '../../../shared/data';
import { appliedText, applyProposal, fetchEchoState, groupsText, historyText, proposeSettings, revertSettings, settingText, SETTING_LABEL, SETTINGS, versionName, type EchoEvidence, type EchoHistoryItem, type EchoProposal, type EchoState, type EchoVersion } from '../../../shared/echo';
import { errorCopy } from '../../../shared/errors';
import { count, fmtViews } from '../../../shared/format';
import { fetchEditInsights, fetchOriginInsights, headlineText, ratioText, medianOf, originText, ORIGIN_LABEL, type EditInsights, type InsightsDimension, type InsightsMetric, type InsightsSource, type OriginInsights } from '../../../shared/insights';

type Load<T> = { state: 'loading' } | { state: 'ready'; insights: T } | { state: 'failed'; message: string };
type Layout = 'charts' | 'table';

const METRIC_WORD: Record<InsightsMetric, string> = { views: 'vizualizărilor', shares: 'distribuirilor' };

function useInsights<T>(fetchInsights: (source: InsightsSource, festival: FestivalId | null) => Promise<T>, source: InsightsSource, festival: FestivalId | null, attempt: number): Load<T> {
  const [load, setLoad] = useState<Load<T>>({ state: 'loading' });
  useEffect(() => {
    let active = true;
    setLoad({ state: 'loading' });
    fetchInsights(source, festival)
      .then((insights) => { if (active) setLoad({ state: 'ready', insights }); })
      .catch((error: unknown) => { if (active) setLoad({ state: 'failed', message: errorCopy(error) }); });
    return () => { active = false; };
  }, [fetchInsights, source, festival, attempt]);
  return load;
}

/** "Ce funcționează" (ECHO, for the festival's content team): which types of edit get the most views and shares. */
export function Insights() {
  const [source, setSource] = useState<InsightsSource>('simulated');
  const [festival, setFestival] = useState<FestivalId | null>(null);
  const [metric, setMetric] = useState<InsightsMetric>('views');
  const [layout, setLayout] = useState<Layout>('charts');
  const [attempt, setAttempt] = useState(0);
  const load = useInsights(fetchEditInsights, source, festival, attempt);
  const origin = useInsights(fetchOriginInsights, source, festival, attempt);

  return (
    <div className="staff-screen">
      <Hud title="Ce funcționează" code="ECHO · staff" className="staff-panel" style={{ ['--c' as string]: AGENT.echo.color }}>
        <div className="staff-controls">
          <Choice label="Sursa datelor" value={source} onChange={setSource} options={[['simulated', 'Date simulate'], ['real', 'Date reale']]} />
          <label className="staff-select">
            <span>Festival</span>
            <select value={festival ?? ''} onChange={(e) => setFestival((e.target.value || null) as FestivalId | null)}>
              <option value="">Toate festivalurile</option>
              {FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
            </select>
          </label>
          <Choice label="Măsura" value={metric} onChange={setMetric} options={[['views', 'Vizualizări'], ['shares', 'Distribuiri']]} />
          <Choice label="Afișare" value={layout} onChange={setLayout} options={[['charts', 'Grafice'], ['table', 'Tabel']]} />
        </div>
        <div className="staff-body">
          {load.state === 'loading' && <p className="staff-note" role="status">Se încarcă…</p>}
          {load.state === 'failed' && (
            <div className="staff-note" role="alert">
              <p>{load.message}</p>
              <button className="btn-o" onClick={() => setAttempt((a) => a + 1)}>Încearcă din nou</button>
            </div>
          )}
          {load.state === 'ready' && <Findings insights={load.insights} metric={metric} layout={layout} onShowSimulated={() => setSource('simulated')} />}
          {load.state === 'ready' && <OriginCard load={origin} metric={metric} />}
          <EchoRecommends source={source} festival={festival} />
        </div>
      </Hud>
    </div>
  );
}

function Choice<T extends string>({ label, value, onChange, options }: { label: string; value: T; onChange: (value: T) => void; options: [T, string][] }) {
  return (
    <div className="filters" role="group" aria-label={label}>
      {options.map(([key, text]) => (
        <button key={key} className={value === key ? 'on' : ''} aria-pressed={value === key} onClick={() => onChange(key)}>{text}</button>
      ))}
    </div>
  );
}

const SimulatedBadge = () => <span className="sim-badge">SIMULAT</span>;

function Findings({ insights, metric, layout, onShowSimulated }: { insights: EditInsights; metric: InsightsMetric; layout: Layout; onShowSimulated: () => void }) {
  if (insights.n_clips === 0 && !insights.simulated) {
    return <p className="staff-note">Încă nu sunt postări legate · <button className="lnk" onClick={onShowSimulated}>vezi datele simulate</button></p>;
  }
  if (insights.n_clips === 0) return <p className="staff-note">Nu sunt clipuri pentru acest festival.</p>;
  return (
    <>
      <p className="ins-headline">{headlineText(insights)}{insights.simulated && <SimulatedBadge />}</p>
      <p className="ins-sub">
        {count(insights.n_clips, 'clip', 'clipuri')}{layout === 'charts' && ` · bara arată mediana ${METRIC_WORD[metric]} per clip`} · grupurile cu
        mai puțin de {count(insights.min_n, 'clip', 'clipuri')} sunt gri și nu intră în concluzie
      </p>
      {layout === 'charts'
        ? <div className="ins-charts">{insights.dimensions.map((d) => <DimensionChart key={d.key} dimension={d} metric={metric} simulated={insights.simulated} />)}</div>
        : <InsightsTable insights={insights} />}
    </>
  );
}

function DimensionChart({ dimension, metric, simulated }: { dimension: InsightsDimension; metric: InsightsMetric; simulated: boolean }) {
  const longest = Math.max(1, ...dimension.groups.map((g) => medianOf(g, metric)));
  return (
    <figure className="ins-chart">
      <figcaption><b>{dimension.label}</b>{simulated && <SimulatedBadge />}</figcaption>
      <ul>
        {dimension.groups.map((g) => (
          <li key={g.value} className={g.low_sample ? 'low' : ''}>
            <span className="ins-label">{g.label}</span>
            <span className="ins-value">{fmtViews(medianOf(g, metric))} · {count(g.n, 'clip', 'clipuri')}{g.low_sample && ' · prea puține clipuri'}</span>
            <svg className="ins-bar" viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true">
              <rect className="track" width="100" height="4" />
              <rect width={(medianOf(g, metric) / longest) * 100} height="4" />
            </svg>
          </li>
        ))}
      </ul>
    </figure>
  );
}

/** "Cu GLOW vs fără GLOW" (US-13): the median of each group; staff never see a fan's posts, only these totals. */
function OriginCard({ load, metric }: { load: Load<OriginInsights>; metric: InsightsMetric }) {
  if (load.state === 'loading') return <p className="staff-note" role="status">Se încarcă comparația cu GLOW…</p>;
  if (load.state === 'failed') return <p className="staff-note" role="alert">Comparația cu GLOW nu s-a încărcat. {load.message}</p>;
  const insights = load.insights;
  const valueOf = (g: OriginInsights['groups'][number]) => (metric === 'views' ? g.median_views : g.median_shares);
  const longest = Math.max(1, ...insights.groups.map((g) => valueOf(g) ?? 0));
  return (
    <figure className="ins-chart ins-origin" aria-label="Cu GLOW vs fără GLOW">
      <figcaption><b>Cu GLOW vs fără GLOW</b>{insights.simulated && <SimulatedBadge />}</figcaption>
      <p className="ins-sub">{originText(insights)}</p>
      <ul>
        {insights.groups.map((g) => {
          const value = valueOf(g);
          return (
            <li key={g.origin} className={g.low_sample ? 'low' : ''}>
              <span className="ins-label">{ORIGIN_LABEL[g.origin]}</span>
              <span className="ins-value">{value === null ? '—' : fmtViews(value)} · {count(g.n, 'postare', 'postări')}{g.low_sample && ' · prea puține postări'}</span>
              <svg className="ins-bar" viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true">
                <rect className="track" width="100" height="4" />
                <rect width={((value ?? 0) / longest) * 100} height="4" />
              </svg>
            </li>
          );
        })}
      </ul>
    </figure>
  );
}

const exact = (n: number) => n.toLocaleString('ro-RO');

function InsightsTable({ insights }: { insights: EditInsights }) {
  return (
    <table className="ins-table">
      {insights.simulated && <caption><SimulatedBadge /></caption>}
      <thead>
        <tr>
          <th scope="col">Dimensiune</th><th scope="col">Tip</th><th scope="col" className="num">Clipuri</th>
          <th scope="col" className="num">Vizualizări (mediană)</th><th scope="col" className="num">Distribuiri (mediană)</th><th scope="col" className="num">Față de toate</th>
        </tr>
      </thead>
      <tbody>
        {insights.dimensions.flatMap((d) => d.groups.map((g) => (
          <tr key={`${d.key}:${g.value}`} className={g.low_sample ? 'low' : ''}>
            <th scope="row">{d.label}</th>
            <td>{g.label}</td>
            <td className="num">{exact(g.n)}{g.low_sample && ' · prea puține'}</td>
            <td className="num">{exact(g.median_views)}</td>
            <td className="num">{exact(g.median_shares)}</td>
            <td className="num">{ratioText(g.vs_overall)}</td>
          </tr>
        )))}
      </tbody>
    </table>
  );
}

type EchoLoad = { state: 'loading' } | { state: 'ready'; echo: EchoState } | { state: 'failed'; message: string };
type Outcome = { failed: boolean; text: string };

/** "ECHO recomandă" (US-24): ECHO proposes edit settings from the data chosen above, a staff member applies them after a
 * confirmation, and sees the active settings, who applied what and when, and "Revino". */
function EchoRecommends({ source, festival }: { source: InsightsSource; festival: FestivalId | null }) {
  const [load, setLoad] = useState<EchoLoad>({ state: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [outcome, setOutcome] = useState<Outcome | null>(null);
  useEffect(() => {
    let active = true;
    fetchEchoState()
      .then((echo) => { if (active) setLoad({ state: 'ready', echo }); })
      .catch((error: unknown) => { if (active) setLoad({ state: 'failed', message: errorCopy(error) }); });
    return () => { active = false; };
  }, [attempt]);

  const change = async (action: () => Promise<void>, done: string): Promise<boolean> => {
    setBusy(true);
    setOutcome(null);
    try {
      await action();
      setOutcome({ failed: false, text: done });
      return true;
    } catch (error) {
      setOutcome({ failed: true, text: errorCopy(error) });
      return false;
    } finally {
      setBusy(false);
      setAttempt((a) => a + 1);
    }
  };
  const apply = (version: number) => change(() => applyProposal(version), `${versionName(version)} e activă: fiecare montaj nou o folosește.`);
  const revert = () => change(() => revertSettings(load.state === 'ready' ? load.echo.active.version : undefined), 'Versiunea anterioară e activă din nou.');

  return (
    <section className="rec" aria-labelledby="rec-title">
      <h3 id="rec-title" className="rec-title">ECHO recomandă</h3>
      <ProposalPanel key={`${source}:${festival ?? ''}`} source={source} festival={festival} busy={busy} onPropose={() => setOutcome(null)} onApply={apply} />
      {outcome && <p className="staff-note rec-outcome" role={outcome.failed ? 'alert' : 'status'}>{outcome.text}</p>}
      {load.state === 'loading' && <p className="staff-note" role="status">Se încarcă setările active…</p>}
      {load.state === 'failed' && (
        <div className="staff-note" role="alert">
          <p>Setările active nu s-au încărcat. {load.message}</p>
          <button className="btn-o" onClick={() => setAttempt((a) => a + 1)}>Încearcă din nou</button>
        </div>
      )}
      {load.state === 'ready' && (
        <div className="rec-state">
          <ActiveSettings active={load.echo.active} busy={busy} onRevert={() => void revert()} />
          <History history={load.echo.history} activeVersion={load.echo.active.version} />
        </div>
      )}
    </section>
  );
}

type ProposalStep = { kind: 'idle' } | { kind: 'working' } | { kind: 'ready'; proposal: EchoProposal } | { kind: 'failed'; message: string };

function ProposalPanel({ source, festival, busy, onPropose, onApply }: { source: InsightsSource; festival: FestivalId | null; busy: boolean; onPropose: () => void; onApply: (version: number) => Promise<boolean> }) {
  const [step, setStep] = useState<ProposalStep>({ kind: 'idle' });
  const [confirming, setConfirming] = useState(false);
  const propose = async () => {
    onPropose();
    setStep({ kind: 'working' });
    setConfirming(false);
    try {
      setStep({ kind: 'ready', proposal: await proposeSettings(source, festival) });
    } catch (error) {
      setStep({ kind: 'failed', message: errorCopy(error) });
    }
  };
  const apply = async (version: number) => {
    if (await onApply(version)) setStep({ kind: 'idle' });
    setConfirming(false);
  };
  const proposal = step.kind === 'ready' ? step.proposal : null;

  return (
    <>
      <p className="ins-sub">
        Din {source === 'simulated' ? 'datele simulate' : 'datele reale'} · {festival ? FESTIVAL[festival].name : 'toate festivalurile'}.
        ECHO doar propune: setările montajelor se schimbă numai când un membru al echipei apasă „Aplică”.
      </p>
      <button className="btn-o" onClick={() => void propose()} disabled={step.kind === 'working'}>{step.kind === 'working' ? 'ECHO compară grupurile…' : 'Generează propunerea'}</button>
      {step.kind === 'failed' && <p className="staff-note rec-outcome" role="alert">{step.message}</p>}
      {proposal && (
        <div className="rec-proposal">
          <div className="ins-charts">{proposal.evidence.map((e) => <EvidenceCard key={e.setting} evidence={e} proposal={proposal} />)}</div>
          {!confirming && <button className="btn" onClick={() => setConfirming(true)} disabled={busy}>Aplică</button>}
          {confirming && (
            <div className="rec-confirm" role="group" aria-label="Confirmă">
              <p>Aplici {versionName(proposal.version).toLowerCase()}{proposal.simulated && ', făcută din date simulate'}? Fiecare montaj pornit de acum o va folosi.</p>
              <button className="btn" onClick={() => void apply(proposal.version)} disabled={busy}>Da, aplică</button>
              <button className="btn-o" onClick={() => setConfirming(false)} disabled={busy}>Renunță</button>
            </div>
          )}
        </div>
      )}
    </>
  );
}

function EvidenceCard({ evidence, proposal }: { evidence: EchoEvidence; proposal: EchoProposal }) {
  return (
    <figure className="ins-chart rec-card">
      <figcaption><b>{SETTING_LABEL[evidence.setting]}</b>{proposal.simulated && <SimulatedBadge />}</figcaption>
      <p className="rec-value">{settingText(evidence.setting, proposal.params)}</p>
      <p className="rec-sentence">{evidence.sentence}</p>
      <p className="rec-evidence">
        Grupuri comparate: {groupsText(evidence)}{evidence.n != null && <> · {count(evidence.n, 'clip', 'clipuri')} · {ratioText(evidence.vs_overall)} față de toate clipurile</>}
      </p>
    </figure>
  );
}

function ActiveSettings({ active, busy, onRevert }: { active: EchoVersion; busy: boolean; onRevert: () => void }) {
  const applied = appliedText(active);
  return (
    <figure className="ins-chart rec-active" aria-label="Setările active">
      <figcaption><b>Setările active · {versionName(active.version)}</b>{active.simulated && <SimulatedBadge />}</figcaption>
      <dl className="rec-params">
        {SETTINGS.map((setting) => (
          <div key={setting}><dt>{SETTING_LABEL[setting]}</dt><dd>{settingText(setting, active.params)}</dd></div>
        ))}
      </dl>
      {applied && <p className="rec-evidence">{applied}</p>}
      {active.version !== 0 && <button className="btn-o" onClick={onRevert} disabled={busy}>Revino</button>}
    </figure>
  );
}

function History({ history, activeVersion }: { history: EchoHistoryItem[]; activeVersion: number }) {
  // the newest apply of the active version is the one in force (history is newest first)
  const current = activeVersion === 0 ? -1 : history.findIndex((v) => v.action === 'apply' && v.version === activeVersion);
  return (
    <figure className="ins-chart rec-history" aria-label="Istoric">
      <figcaption><b>Istoric</b></figcaption>
      {history.length === 0 ? <p className="rec-evidence">Încă nu s-a aplicat nicio propunere.</p> : (
        <ol>
          {history.map((v, i) => (
            <li key={`${i}:${v.action}:${v.version}`}>
              <span className="rec-row"><b>{versionName(v.version)}</b>{i === current && <span className="rec-tag">ACTIVĂ</span>}{v.simulated && <SimulatedBadge />}</span>
              <span className="rec-evidence">{historyText(v)}</span>
              <span className="rec-evidence">{SETTINGS.map((setting) => `${SETTING_LABEL[setting]}: ${settingText(setting, v.params)}`).join(' · ')}</span>
            </li>
          ))}
        </ol>
      )}
    </figure>
  );
}
