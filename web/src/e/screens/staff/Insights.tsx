import { useEffect, useState } from 'react';
import { Hud } from '../../App';
import { AGENT, FESTIVALS, type FestivalId } from '../../../shared/data';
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
