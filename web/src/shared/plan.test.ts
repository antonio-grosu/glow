import { afterEach, describe, expect, it, vi } from 'vitest';
import { fetchPlanReport, planFromLine } from './plan';
import { buildRun, replayLimit } from './pipeline';
import { PLAN_LINES } from './mocks/runs';

afterEach(() => { vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

describe('GLOW planning', () => {
  it('reads both actual backend summaries and rejects unrelated lines', () => {
    expect(planFromLine(PLAN_LINES.llm)).toEqual({ used: 'llm', lead: 'Deschid cu țipătul tău de la drop, apoi drona arată toată plaja.' });
    expect(planFromLine(PLAN_LINES.rules)).toEqual({ used: 'rules' });
    expect(planFromLine('GLOW: finished')).toBeNull();
  });
  it('places the plan after HOOK and before rendering for solo and crew', () => {
    for (const kind of ['solo', 'crew'] as const) {
      const script = buildRun({ plan: { used: 'llm', lead: 'Motivul montajului.' } }, kind);
      const result = script.events.find((event) => event.text === 'Motivul montajului.')!;
      expect(result.at).toBeGreaterThanOrEqual(script.windows.hook[1]);
      expect(result.at).toBeLessThan(script.windows.render[0]);
      expect(script.hasPlan).toBe(true);
    }
  });
  it('reaches the live planning step before the final EDL exists', () => {
    const script = buildRun({ plan: null });
    const limit = replayLimit({ sync: null, sent: null, hook: null, plan: null }, false);
    expect(limit).toBeGreaterThan(script.windows.plan[0]);
    expect(limit).toBeLessThan(script.windows.plan[1]);
  });
  it('keeps older runs without a planning step', () => {
    expect(buildRun({}).hasPlan).toBe(false);
    expect(buildRun({ plan: null }).hasPlan).toBe(true);
    expect(buildRun({ plan: null }).events.some((event) => event.text.startsWith('Planific montajul'))).toBe(true);
  });
  it('treats a missing legacy report as absent, but exposes server failures', async () => {
    vi.stubEnv('VITE_API_MOCKS', '0');
    vi.stubGlobal('fetch', vi.fn().mockResolvedValueOnce(new Response('{}', { status: 404 })).mockResolvedValueOnce(new Response('{}', { status: 503 })));
    await expect(fetchPlanReport('old')).resolves.toBeNull();
    await expect(fetchPlanReport('failed')).rejects.toMatchObject({ status: 503 });
  });
  it('reads only the public plan from glow.json', async () => {
    vi.stubEnv('VITE_API_MOCKS', '0');
    const fetch = vi.fn().mockResolvedValue(new Response(JSON.stringify({ plan: { used: 'rules', reasons: ['Un motiv.', 'Alt motiv.'], why_rules: 'no_key' } })));
    vi.stubGlobal('fetch', fetch);
    await expect(fetchPlanReport('clip')).resolves.toEqual({ used: 'rules', reasons: ['Un motiv.', 'Alt motiv.'] });
    expect(fetch.mock.calls[0][0]).toBe('/api/runs/clip/files/glow.json');
  });
});
