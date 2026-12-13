/**
 * BE-27 before it exists: ECHO's proposals and the applied settings, kept in memory until the page reloads. A
 * "simulated" proposal is built from the simulated insights (mocks/insights.ts: the best group per setting, its n
 * scaled to the festival); "real" answers 409 not_enough_data, as there are no linked posts yet. Version 0 is today's
 * rules; revert goes back to the version applied before. A fan gets 403.
 */
import type { EchoEvidence, EchoParams, EchoProposal, EchoVersion } from '../echo';
import { FESTIVAL_SHARE, isFestival } from './insights';
import type { MockAnswer, MockRoute } from '.';

const TODAY: EchoVersion = {
  version: 0,
  params: { hook_order: ['scream_drop', 'scream', 'singing_chorus', 'singing', 'cheering'], shot_beats: 2, target_duration_s: 30, official_share_at_drop: 0.4 },
  simulated: false, applied_by: null, applied_at: null, reverted_at: null,
};
const SIMULATED_PARAMS: EchoParams = { hook_order: ['scream_drop', 'scream', 'singing_chorus', 'singing', 'cheering'], shot_beats: 3, target_duration_s: 15, official_share_at_drop: 0.2 };
const SIMULATED_EVIDENCE: EchoEvidence[] = [
  { setting: 'hook_order', groups: ['țipătul de la drop', 'un țipăt', 'refrenul cântat', 'cântatul fanului', 'uralele'], n: 143, vs_overall: 1.42,
    sentence: 'Deschide cu țipătul de la drop: clipurile care încep așa au de 1,4 ori mai multe vizualizări decât clipul obișnuit.' },
  { setting: 'shot_beats', groups: ['sub 1 s', '1–2 s', '2–4 s', 'peste 4 s'], n: 254, vs_overall: 1.21,
    sentence: 'Cadre de 3 bătăi, cam 1–2 s: clipurile cu cadre de 1–2 s au de 1,2 ori mai multe vizualizări.' },
  { setting: 'target_duration_s', groups: ['până la 15 s', '15–30 s', '30–60 s', 'peste 60 s'], n: 188, vs_overall: 1.14,
    sentence: 'Clipuri de cel mult 15 s: au de 1,1 ori mai multe vizualizări decât clipul obișnuit.' },
  { setting: 'official_share_at_drop', groups: ['0%', '1–20%', '21–40%'], n: 301, vs_overall: 1.12,
    sentence: 'Cel mult 20% imagini oficiale la drop: clipurile cu 1–20% imagini oficiale au de 1,1 ori mai multe vizualizări.' },
];

const versions: EchoVersion[] = [TODAY];
const activeStack: number[] = [0];

const error = (status: number, code: string, detail: string): MockAnswer => ({ status, body: { detail, code } });
const forbidden = () => (sessionStorage.getItem('glow.mockSession') === 'u_staff01' ? null : error(403, 'forbidden', 'only festival staff can do this'));
const activeVersion = () => versions.find((v) => v.version === activeStack[activeStack.length - 1])!;

function propose(body: unknown): MockAnswer {
  const { source, festival } = (body ?? {}) as { source?: string; festival?: string | null };
  if (source !== 'simulated') return error(409, 'not_enough_data', 'no group has 5 clips with verified stats yet');
  const asked = festival ?? null;
  const share = isFestival(asked) ? FESTIVAL_SHARE[asked] : 1;
  const evidence = SIMULATED_EVIDENCE.map((e) => ({ ...e, n: Math.round(e.n * share) }));
  const proposal: EchoProposal = { version: versions.length, params: SIMULATED_PARAMS, evidence, simulated: true };
  versions.push({ version: proposal.version, params: proposal.params, simulated: true, applied_by: null, applied_at: null, reverted_at: null });
  return { status: 201, body: proposal };
}

function apply(version: number): MockAnswer {
  const found = versions.find((v) => v.version === version && v.version !== 0);
  if (!found) return error(404, 'not_found', `no proposal ${version}`);
  Object.assign(found, { applied_by: { display_name: 'Ana' }, applied_at: new Date().toISOString(), reverted_at: null });
  activeStack.push(version);
  return { body: { active: version } };
}

function revert(): MockAnswer {
  if (activeStack.length === 1) return error(409, 'nothing_to_revert', "today's rules are already active");
  activeVersion().reverted_at = new Date().toISOString();
  activeStack.pop();
  return { body: { active: activeVersion().version } };
}

function state(): MockAnswer {
  const history = versions.filter((v) => v.applied_at).sort((a, b) => b.applied_at!.localeCompare(a.applied_at!));
  return { body: { active: activeVersion(), history } };
}

export const echoMocks: MockRoute[] = [
  { method: 'POST', path: '/api/staff/echo/proposals', answer: ({ body }) => forbidden() ?? propose(body) },
  { method: 'POST', path: '/api/staff/echo/proposals/:version/apply', answer: ({ params }) => forbidden() ?? apply(Number(params.version)) },
  { method: 'POST', path: '/api/staff/echo/revert', answer: () => forbidden() ?? revert() },
  { method: 'GET', path: '/api/staff/echo/params', answer: () => forbidden() ?? state() },
];
