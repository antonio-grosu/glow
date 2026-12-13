import { useEffect, useState } from 'react';
import { Card } from '../../../design/Card';
import { Button } from '../../../design/Button';
import { Select } from '../../../design/Select';
import { SimulatedBadge } from '../../../design/SimulatedBadge';
import { Table } from '../../../design/Table';
import { EmptyState } from '../../../design/EmptyState';
import { Badge } from '../../../design/Badge';
import './staff.css';
import { FESTIVAL, FESTIVALS, type FestivalId } from '../../../shared/data';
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
    <div className="staff-screen staff-design">
      <Card heading="Ce funcționează" className="staff-panel">
        <p className="staff-count">ECHO · staff</p>
        <div className="staff-controls">
          <Choice label="Sursa datelor" value={source} onChange={setSource} options={[['simulated', 'Date simulate'], ['real', 'Date reale']]} />
          <Select label="Festival" value={festival ?? ''} onChange={(e) => setFestival((e.target.value || null) as FestivalId | null)}>
              <option value="">Toate festivalurile</option>
              {FESTIVALS.map((f) => <option key={f.id} value={f.id}>{f.name}</option>)}
          </Select>
          <Choice label="Măsura" value={metric} onChange={setMetric} options={[['views', 'Vizualizări'], ['shares', 'Distribuiri']]} />
          <Choice label="Afișare" value={layout} onChange={setLayout} options={[['charts', 'Grafice'], ['table', 'Tabel']]} />
        </div>
        <div className="staff-body">
          {load.state === 'loading' && <div role="status"><EmptyState title="Se încarcă…" /></div>}
          {load.state === 'failed' && (
            <div className="staff-note" role="alert">
              <EmptyState title="Nu am putut încărca datele." action={<Button variant="secondary" onClick={() => setAttempt((a) => a + 1)}>Încearcă din nou</Button>}>{load.message}</EmptyState>
            </div>
          )}
          {load.state === 'ready' && <Findings insights={load.insights} metric={metric} layout={layout} onShowSimulated={() => setSource('simulated')} />}
          {load.state === 'ready' && <OriginCard load={origin} metric={metric} />}
          <EchoRecommends source={source} festival={festival} />
        </div>
      </Card>
    </div>
  );
}

function Choice<T extends string>({ label, value, onChange, options }: { label: string; value: T; onChange: (value: T) => void; options: [T, string][] }) {
  return (
    <div className="staff-filters" role="group" aria-label={label}>
      {options.map(([key, text]) => (
        <Button key={key} variant="secondary" aria-pressed={value === key} onClick={() => onChange(key)}>{text}</Button>
      ))}
    </div>
  );
}

function Findings({ insights, metric, layout, onShowSimulated }: { insights: EditInsights; metric: InsightsMetric; layout: Layout; onShowSimulated: () => void }) {
  if (insights.n_clips === 0 && !insights.simulated) {
    return <EmptyState title="Încă nu sunt postări legate" action={<Button variant="secondary" onClick={onShowSimulated}>vezi datele simulate</Button>} />;
  }
  if (insights.n_clips === 0) return <EmptyState title="Nu sunt clipuri pentru acest festival." />;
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
    <Card role="figure" aria-label={dimension.label} className="ins-chart">
      <div className="ins-chart-heading"><b>{dimension.label}</b>{simulated && <SimulatedBadge />}</div>
      <ul>
        {dimension.groups.map((g) => (
          <li key={g.value} className={g.low_sample ? 'low' : ''}>
            <span className="ins-label">{g.label}</span>
            <span className="ins-value ds-num">{fmtViews(medianOf(g, metric))} · {count(g.n, 'clip', 'clipuri')}{g.low_sample && ' · prea puține clipuri'}</span>
            <svg className="ins-bar" viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true">
              <rect className="track" width="100" height="4" />
              <rect width={(medianOf(g, metric) / longest) * 100} height="4" />
            </svg>
          </li>
        ))}
      </ul>
    </Card>
  );
}

/** "Cu GLOW vs fără GLOW" (US-13): the median of each group; staff never see a fan's posts, only these totals. */
function OriginCard({ load, metric }: { load: Load<OriginInsights>; metric: InsightsMetric }) {
  if (load.state === 'loading') return <div role="status"><EmptyState title="Se încarcă comparația cu GLOW…" /></div>;
  if (load.state === 'failed') return <div role="alert"><EmptyState title="Comparația cu GLOW nu s-a încărcat.">{load.message}</EmptyState></div>;
  const insights = load.insights;
  const valueOf = (g: OriginInsights['groups'][number]) => (metric === 'views' ? g.median_views : g.median_shares);
  const longest = Math.max(1, ...insights.groups.map((g) => valueOf(g) ?? 0));
  return (
    <Card role="figure" className="ins-chart ins-origin" aria-label="Cu GLOW vs fără GLOW">
      <div className="ins-chart-heading"><b>Cu GLOW vs fără GLOW</b>{insights.simulated && <SimulatedBadge />}</div>
      <p className="ins-sub">{originText(insights)}</p>
      <ul>
        {insights.groups.map((g) => {
          const value = valueOf(g);
          return (
            <li key={g.origin} className={g.low_sample ? 'low' : ''}>
              <span className="ins-label">{ORIGIN_LABEL[g.origin]}</span>
              <span className="ins-value ds-num">{value === null ? '—' : fmtViews(value)} · {count(g.n, 'postare', 'postări')}{g.low_sample && ' · prea puține postări'}</span>
              <svg className="ins-bar" viewBox="0 0 100 4" preserveAspectRatio="none" aria-hidden="true">
                <rect className="track" width="100" height="4" />
                <rect width={((value ?? 0) / longest) * 100} height="4" />
              </svg>
            </li>
          );
        })}
      </ul>
    </Card>
  );
}

const exact = (n: number) => n.toLocaleString('ro-RO');

function InsightsTable({ insights }: { insights: EditInsights }) {
  return (
    <Table caption={<>Rezultatele montajelor {insights.simulated && <SimulatedBadge />}</>} className="ins-table">
      <thead>
        <tr>
          <th scope="col">Dimensiune</th><th scope="col">Tip</th><th scope="col" className="ds-num">Clipuri</th>
          <th scope="col" className="ds-num">Vizualizări (mediană)</th><th scope="col" className="ds-num">Distribuiri (mediană)</th><th scope="col" className="ds-num">Față de toate</th>
        </tr>
      </thead>
      <tbody>
        {insights.dimensions.flatMap((d) => d.groups.map((g) => (
          <tr key={`${d.key}:${g.value}`} className={g.low_sample ? 'low' : ''}>
            <th scope="row">{d.label}</th>
            <td>{g.label}</td>
            <td className="ds-num">{exact(g.n)}{g.low_sample && ' · prea puține'}</td>
            <td className="ds-num">{exact(g.median_views)}</td>
            <td className="ds-num">{exact(g.median_shares)}</td>
            <td className="ds-num">{ratioText(g.vs_overall)}</td>
          </tr>
        )))}
      </tbody>
    </Table>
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
      {load.state === 'loading' && <div role="status"><EmptyState title="Se încarcă setările active…" /></div>}
      {load.state === 'failed' && (
        <div className="staff-note" role="alert">
          <EmptyState title={`Setările active nu s-au încărcat. ${load.message}`} action={<Button variant="secondary" onClick={() => setAttempt((a) => a + 1)}>Încearcă din nou</Button>} />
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
      <Button variant="secondary" onClick={() => void propose()} disabled={step.kind === 'working'}>{step.kind === 'working' ? 'ECHO compară grupurile…' : 'Generează propunerea'}</Button>
      {step.kind === 'failed' && <p className="staff-note rec-outcome" role="alert">{step.message}</p>}
      {proposal && (
        <div className="rec-proposal">
          <div className="ins-charts">{proposal.evidence.map((e) => <EvidenceCard key={e.setting} evidence={e} proposal={proposal} />)}</div>
          {!confirming && <Button onClick={() => setConfirming(true)} disabled={busy}>Aplică</Button>}
          {confirming && (
            <div className="rec-confirm" role="group" aria-label="Confirmă">
              <p>Aplici {versionName(proposal.version).toLowerCase()}{proposal.simulated && ', făcută din date simulate'}? Fiecare montaj pornit de acum o va folosi.</p>
              <Button onClick={() => void apply(proposal.version)} disabled={busy}>Da, aplică</Button>
              <Button variant="secondary" onClick={() => setConfirming(false)} disabled={busy}>Renunță</Button>
            </div>
          )}
        </div>
      )}
    </>
  );
}

function EvidenceCard({ evidence, proposal }: { evidence: EchoEvidence; proposal: EchoProposal }) {
  return (
    <Card role="figure" aria-label={SETTING_LABEL[evidence.setting]} className="ins-chart rec-card">
      <div className="ins-chart-heading"><b>{SETTING_LABEL[evidence.setting]}</b>{proposal.simulated && <SimulatedBadge />}</div>
      <p className="rec-value">{settingText(evidence.setting, proposal.params)}</p>
      <p className="rec-sentence">{evidence.sentence}</p>
      <p className="rec-evidence">
        Grupuri comparate: {groupsText(evidence)}{evidence.n != null && <> · {count(evidence.n, 'clip', 'clipuri')} · {ratioText(evidence.vs_overall)} față de toate clipurile</>}
      </p>
    </Card>
  );
}

function ActiveSettings({ active, busy, onRevert }: { active: EchoVersion; busy: boolean; onRevert: () => void }) {
  const applied = appliedText(active);
  return (
    <Card role="figure" className="ins-chart rec-active" aria-label="Setările active">
      <div className="ins-chart-heading"><b>Setările active · {versionName(active.version)}</b>{active.simulated && <SimulatedBadge />}</div>
      <dl className="rec-params">
        {SETTINGS.map((setting) => (
          <div key={setting}><dt>{SETTING_LABEL[setting]}</dt><dd className={setting === 'hook_order' ? undefined : 'ds-num'}>{settingText(setting, active.params)}</dd></div>
        ))}
      </dl>
      {applied && <p className="rec-evidence">{applied}</p>}
      {active.version !== 0 && <Button variant="secondary" onClick={onRevert} disabled={busy}>Revino</Button>}
    </Card>
  );
}

function History({ history, activeVersion }: { history: EchoHistoryItem[]; activeVersion: number }) {
  // the newest apply of the active version is the one in force (history is newest first)
  const current = activeVersion === 0 ? -1 : history.findIndex((v) => v.action === 'apply' && v.version === activeVersion);
  return (
    <Card role="figure" className="ins-chart rec-history" aria-label="Istoric">
      <div className="ins-chart-heading"><b>Istoric</b></div>
      {history.length === 0 ? <EmptyState title="Încă nu s-a aplicat nicio propunere." /> : (
        <ol>
          {history.map((v, i) => (
            <li key={`${i}:${v.action}:${v.version}`}>
              <span className="rec-row"><b>{versionName(v.version)}</b>{i === current && <Badge tone="success">ACTIVĂ</Badge>}{v.simulated && <SimulatedBadge />}</span>
              <span className="rec-evidence">{historyText(v)}</span>
              <span className="rec-evidence">{SETTINGS.map((setting) => `${SETTING_LABEL[setting]}: ${settingText(setting, v.params)}`).join(' · ')}</span>
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}
