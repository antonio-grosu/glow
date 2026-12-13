/**
 * BE-27 before it exists: ECHO's proposals and the applied settings, kept in memory until the page reloads. A
 * "simulated" proposal is built from the simulated insights (mocks/insights.ts: the best group per setting, its n
 * scaled to the festival); "real" answers 409 not_enough_data, as there are no linked posts yet. Version 0 is today's
 * rules; revert goes back to the version applied before. A fan gets 403.
 */
import type { EchoEvidence, EchoGroup, EchoHistoryItem, EchoParams, EchoProposal, EchoVersion } from '../echo';
import { FESTIVAL_SHARE, isFestival } from './insights';
import type { MockAnswer, MockRoute } from '.';

// Version 0 as glow/style_params.py sends it: null = today's rule.
const TODAY: EchoVersion = {
  version: 0,
  params: { hook_order: null, shot_beats: 2, target_duration_s: null, official_share_at_drop: 0.4 },
  simulated: false, source: null, festival: null, applied_by: null, applied_at: null,
};
// shot_beats is never proposed (BE-27): it stays at today's 2 beats.
const SIMULATED_PARAMS: EchoParams = { hook_order: ['scream_drop', 'scream', 'singing_chorus'], shot_beats: 2, target_duration_s: 15, official_share_at_drop: 0.2 };
const groups = (labels: string[]): EchoGroup[] => labels.map((label) => ({ value: label, label, n: 40, vs_overall: 1 }));
const SIMULATED_EVIDENCE: EchoEvidence[] = [
  { setting: 'hook_order', groups: groups(['țipătul de la drop', 'un țipăt', 'refrenul cântat', 'cântatul fanului', 'uralele']), n: 143, vs_overall: 1.42,
    sentence: 'Deschide cu țipătul de la drop: clipurile care încep așa au de 1,4 ori mai multe vizualizări decât clipul obișnuit.' },
  { setting: 'shot_beats', groups: groups(['sub 1 s', '1–2 s', '2–4 s', 'peste 4 s']), n: null, vs_overall: null,
    sentence: 'GLOW nu are încă o setare care să scurteze cadrele (cadrul larg de la drop nu schimbă lungimea medie a cadrelor), așa că rămâne valoarea de azi: cadrul larg de la drop ține 2 bătăi.' },
  { setting: 'target_duration_s', groups: groups(['până la 15 s', '15–30 s', '30–60 s', 'peste 60 s']), n: 188, vs_overall: 1.14,
    sentence: 'Clipuri de cel mult 15 s: au de 1,1 ori mai multe vizualizări decât clipul obișnuit.' },
  { setting: 'official_share_at_drop', groups: groups(['0%', '1–20%', '21–40%']), n: 301, vs_overall: 1.12,
    sentence: 'Cel mult 20% imagini oficiale la drop: clipurile cu 1–20% imagini oficiale au de 1,1 ori mai multe vizualizări.' },
];

const versions: EchoVersion[] = [TODAY];
const activeStack: number[] = [0];
const log: EchoHistoryItem[] = [];   // newest first, like echo_params_log

const error = (status: number, code: string, detail: string): MockAnswer => ({ status, body: { detail, code } });
const forbidden = () => (sessionStorage.getItem('glow.mockSession') === 'u_staff01' ? null : error(403, 'forbidden', 'only festival staff can do this'));
const activeVersion = () => versions.find((v) => v.version === activeStack[activeStack.length - 1])!;

function propose(body: unknown): MockAnswer {
  const { source, festival } = (body ?? {}) as { source?: string; festival?: string | null };
  if (source !== 'simulated') return error(409, 'not_enough_data', 'no group has 5 clips with verified stats yet');
  const asked = festival ?? null;
  const share = isFestival(asked) ? FESTIVAL_SHARE[asked] : 1;
  const evidence = SIMULATED_EVIDENCE.map((e) => ({ ...e, n: e.n == null ? null : Math.round(e.n * share) }));
  const proposal: EchoProposal = { version: versions.length, params: SIMULATED_PARAMS, evidence, simulated: true, source: 'simulated', festival: asked };
  versions.push({ version: proposal.version, params: proposal.params, simulated: true, source: 'simulated', festival: asked, applied_by: null, applied_at: null });
  return { status: 201, body: proposal };
}

function apply(version: number): MockAnswer {
  const found = versions.find((v) => v.version === version && v.version !== 0);
  if (!found) return error(404, 'not_found', `no proposal ${version}`);
  const at = new Date().toISOString();
  Object.assign(found, { applied_by: { id: 'u_staff01', display_name: 'Ana' }, applied_at: at });
  activeStack.push(version);
  log.unshift({ version, action: 'apply', at, by: { id: 'u_staff01', display_name: 'Ana' }, simulated: found.simulated, source: found.source, festival: found.festival, params: found.params });
  return { body: { active: version } };
}

function revert(body: unknown): MockAnswer {
  if (activeStack.length === 1) return error(409, 'nothing_to_revert', "today's rules are already active");
  const asked = (body as { version?: number } | null)?.version;
  if (asked !== undefined && asked !== activeVersion().version) return error(409, 'version_not_active', `version ${asked} is no longer active`);
  const gone = activeVersion();
  log.unshift({ version: gone.version, action: 'revert', at: new Date().toISOString(), by: { id: 'u_staff01', display_name: 'Ana' }, simulated: gone.simulated, source: gone.source, festival: gone.festival, params: gone.params });
  activeStack.pop();
  return { body: { active: activeVersion().version } };
}

function state(): MockAnswer {
  return { body: { active: activeVersion(), history: log } };
}

export const echoMocks: MockRoute[] = [
  { method: 'POST', path: '/api/staff/echo/proposals', answer: ({ body }) => forbidden() ?? propose(body) },
  { method: 'POST', path: '/api/staff/echo/proposals/:version/apply', answer: ({ params }) => forbidden() ?? apply(Number(params.version)) },
  { method: 'POST', path: '/api/staff/echo/revert', answer: ({ body }) => forbidden() ?? revert(body) },
  { method: 'GET', path: '/api/staff/echo/params', answer: () => forbidden() ?? state() },
];
