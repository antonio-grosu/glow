/**
 * "ECHO recomandă" (BE-27, US-24): ECHO proposes edit settings from the insights, with the evidence; a staff member
 * applies them, sees the active version and its history, and reverts it. Version 0 is today's rules.
 */
import { apiFetch, getJson } from './api';
import type { FestivalId } from './data';
import { count } from './format';
import type { InsightsSource } from './insights';
import { fmtBucharest } from './time';

/** The settings as BE-27 sends them (glow/style_params.py): null means "today's rule" (version 0: hook_order and
 * target_duration_s are null; shot_beats 2; official_share_at_drop 0.4). */
export interface EchoParams { hook_order: string[] | null; shot_beats: number | null; target_duration_s: number | null; official_share_at_drop: number | null }
export type EchoSetting = keyof EchoParams;

/** One compared group of the insights (glow/agents/echo.py). */
export interface EchoGroup { value: string; label: string; n: number; vs_overall: number | null; low_sample?: boolean }
/** n and vs_overall are null for a setting that keeps today's value (shot_beats is never proposed). */
export interface EchoEvidence { setting: EchoSetting; value?: unknown; groups: EchoGroup[]; n: number | null; vs_overall: number | null; sentence: string }
export interface EchoProposal { version: number; params: EchoParams; evidence: EchoEvidence[]; simulated: boolean; source?: string; festival?: string | null }

/** GET /api/staff/echo/params "active". */
export interface EchoVersion {
  version: number;
  params: EchoParams;
  simulated: boolean;
  source?: string | null;
  festival?: string | null;
  applied_by: { id?: string | null; display_name: string | null } | null;
  applied_at: string | null;
}
/** One apply or revert, newest first (who: display name only, never an email). */
export interface EchoHistoryItem {
  version: number;
  action: 'apply' | 'revert';
  at: string;
  by: { id?: string | null; display_name: string | null } | null;
  simulated: boolean;
  source?: string | null;
  festival?: string | null;
  params: EchoParams;
}
export interface EchoState { active: EchoVersion; history: EchoHistoryItem[] }

const postJson = (body: unknown): RequestInit => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

export const fetchEchoState = () => getJson<EchoState>('/api/staff/echo/params');

/** A new proposal from the chosen data; 409 not_enough_data when no group has enough clips to drive one. */
export async function proposeSettings(source: InsightsSource, festival: FestivalId | null): Promise<EchoProposal> {
  return (await apiFetch('/api/staff/echo/proposals', postJson({ source, festival }))).json();
}

export async function applyProposal(version: number): Promise<void> {
  await apiFetch(`/api/staff/echo/proposals/${version}/apply`, { method: 'POST' });
}

/** Back to the version that was active before; 409 nothing_to_revert when today's rules are already active. Naming
 * the version being reverted makes two staff pressing "Revino" at once undo one version, not two
 * (409 version_not_active for the second). */
export async function revertSettings(version?: number): Promise<void> {
  await apiFetch('/api/staff/echo/revert', version === undefined ? { method: 'POST' } : postJson({ version }));
}

export const SETTING_LABEL: Record<EchoSetting, string> = {
  hook_order: 'Deschiderea preferată',
  shot_beats: 'Lungimea cadrului',
  target_duration_s: 'Lungimea clipului',
  official_share_at_drop: 'Imagini oficiale la drop',
};
export const SETTINGS = Object.keys(SETTING_LABEL) as EchoSetting[];

const MOMENT: Record<string, string> = {
  scream_drop: 'țipătul de la drop', scream: 'un țipăt', singing_chorus: 'refrenul cântat', singing: 'cântatul fanului', cheering: 'uralele',
};

const VALUE_TEXT: Record<EchoSetting, (params: EchoParams) => string> = {
  hook_order: (params) => (params.hook_order?.length
    ? params.hook_order.map((moment) => MOMENT[moment] ?? moment).join(' › ')
    : 'regula de azi: cel mai puternic moment'),
  shot_beats: (params) => (params.shot_beats == null ? 'regula de azi' : count(params.shot_beats, 'bătaie', 'bătăi')),
  target_duration_s: (params) => (params.target_duration_s == null ? 'regula de azi: cât cer momentele fanului' : `${params.target_duration_s} s`),
  official_share_at_drop: (params) => (params.official_share_at_drop == null
    ? 'regula de azi' : `cel mult ${Math.round(params.official_share_at_drop * 100)}%`),
};

export const settingText = (setting: EchoSetting, params: EchoParams) => VALUE_TEXT[setting](params);

export const versionName = (version: number) => (version === 0 ? 'Versiunea 0 · regulile de azi' : `Versiunea ${version}`);

/** Who applied the active version and when, in the festival's time; null for today's rules, which nobody applied. */
export function appliedText(version: EchoVersion): string | null {
  if (!version.applied_at) return null;
  const who = version.applied_by?.display_name ?? 'un membru al echipei';
  return `Aplicată de ${who} la ${fmtBucharest(version.applied_at)}`;
}

/** One history line: "Aplicată de Ana la …" or "Anulată de Ana la …". */
export function historyText(item: EchoHistoryItem): string {
  const who = item.by?.display_name ?? 'un membru al echipei';
  return `${item.action === 'revert' ? 'Anulată' : 'Aplicată'} de ${who} la ${fmtBucharest(item.at)}`;
}

/** The groups an evidence line compared, by their Romanian labels. */
export const groupsText = (evidence: EchoEvidence) => evidence.groups.map((g) => g.label ?? g.value).join(' · ');
