import { useEffect, useState } from 'react';
import { fetchPlanReport, type PlanReport } from '../../shared/plan';

export function PlanReasons({ runId }: { runId: string }) {
  const [report, setReport] = useState<PlanReport | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);
  useEffect(() => {
    let active = true;
    setReport(null);
    setFailed(false);
    fetchPlanReport(runId).then(
      (value) => { if (active) setReport(value); },
      () => { if (active) setFailed(true); },
    );
    return () => { active = false; };
  }, [runId, attempt]);
  if (failed) return <p role="status">Nu am putut încărca explicațiile montajului. <button className="lnk" onClick={() => setAttempt((value) => value + 1)}>Încearcă din nou</button></p>;
  if (!report || report.reasons.length === 0) return null;
  return (
    <section className="plan-reasons" aria-label="De ce așa">
      <h3>De ce așa</h3>
      {report.used === 'rules' && <small>plan din reguli</small>}
      <ul>{report.reasons.slice(0, 4).map((reason, index) => <li key={index}>{reason}</li>)}</ul>
    </section>
  );
}
