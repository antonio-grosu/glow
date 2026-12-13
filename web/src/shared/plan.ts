/**
 * GLOW's planning step (BE-23): after HOOK, Claude plans the edit inside the rules, or the rules' edit is kept. The
 * studio reads who planned it from the step's line; the result reads the fan's reasons ("De ce așa") from the run's
 * report, glow.json. Runs from before the step have neither.
 */
import { ApiError, getJson } from './api';

/** The planning step as its line tells it: who planned the edit and, when Claude did, its first reason. */
export type PlanStep = { used: 'llm'; lead: string } | { used: 'rules' };
/** What the run's report says about the step: who planned the edit and 2–4 reasons in Romanian for the fan. */
export interface PlanReport { used: 'llm' | 'rules'; reasons: string[] }

const RULES_LINE = 'GLOW: plan: reguli';
const CLAUDE_LINE = /^GLOW: (.+) \(plan: Claude, [^)]*\)$/;

/** glow/planner.py summary(): "GLOW: <first reason> (plan: Claude, …)" or "GLOW: plan: reguli (<why>)"; null for any other line. */
export function planFromLine(line: string): PlanStep | null {
  if (line.startsWith(RULES_LINE)) return { used: 'rules' };
  const claude = CLAUDE_LINE.exec(line);
  return claude ? { used: 'llm', lead: claude[1] } : null;
}

/** The planning step's report in the run's glow.json, or null for a run from before the step. */
export async function fetchPlanReport(runId: string): Promise<PlanReport | null> {
  try {
    const { plan } = await getJson<{ plan?: PlanReport }>(`/api/runs/${encodeURIComponent(runId)}/files/glow.json`);
    return plan ? { used: plan.used, reasons: plan.reasons } : null;
  } catch (error) {
    if (error instanceof ApiError && error.status === 404) return null;
    throw error;
  }
}
