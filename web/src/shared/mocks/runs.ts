/**
 * BE-23 before it is merged: GLOW's planning step in a run's report, GET /api/runs/:id/files/glow.json. fan_02's
 * edit was planned by Claude, fan_01's by the rules (no API key), and the other clips are from before the step, so
 * their report has no plan. The step's line arrives in the run's events, which need the real backend: PLAN_LINES are
 * the lines glow/planner.py summary() writes.
 */
import { mockClips } from './clips';
import type { MockRoute } from '.';

export const PLAN_LINES = {
  llm: 'GLOW: Deschid cu țipătul tău de la drop, apoi drona arată toată plaja. (plan: Claude, 1 try, 8.4 s)',
  rules: 'GLOW: plan: reguli (no API key)',
};

const TOKENS = { input_tokens: 2140, output_tokens: 1310, cache_creation_input_tokens: 0, cache_read_input_tokens: 11820 };
const NO_TOKENS = { input_tokens: 0, output_tokens: 0, cache_creation_input_tokens: 0, cache_read_input_tokens: 0 };

const byClaude = {
  used: 'llm', tries: 1, problems: [], tokens: TOKENS, cost_usd: 0.0373, cost_is_estimate: true, seconds: 8.4, why_rules: null,
  reasons: [
    'Deschid cu țipătul tău de la drop, apoi drona arată toată plaja.',
    'Tai pe beat, ca refrenul să curgă fără pauze.',
    'Clipul e 88% filmarea ta.',
    'Vocea ta e mai tare; nu am adăugat niciun sunet.',
  ],
};

const byRules = {
  used: 'rules', tries: 0, problems: [], tokens: NO_TOKENS, cost_usd: 0, cost_is_estimate: true, seconds: 0, why_rules: 'no_key',
  reasons: [
    'Deschid cu țipătul tău de la drop, ca să te prindă din prima secundă.',
    'Clipul e 93% filmarea ta.',
    'Camera de pe scenă doar unde ajută: la drop sau unde nu se vedea.',
    'Vocea ta e mai tare; nu am adăugat niciun sunet.',
  ],
};

const PLANS: Record<string, typeof byRules | typeof byClaude> = { 'fan_02.mp4': byClaude, 'fan_01.mp4': byRules };

export const runsMocks: MockRoute[] = [
  {
    method: 'GET', path: '/api/runs/:id/files/glow.json', answer: ({ params }) => {
      const clip = mockClips.find((c) => c.id === params.id);
      if (!clip) return null;
      const plan = PLANS[clip.original_name];
      return { body: { clip: clip.original_name, ...(plan && { plan }) } };
    },
  },
];
