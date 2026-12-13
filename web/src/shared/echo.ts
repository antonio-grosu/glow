/**
 * "ECHO recomandă" (BE-27, US-24): ECHO proposes edit settings from the insights, with the evidence; a staff member
 * applies them, sees the active version and its history, and reverts it. Version 0 is today's rules.
 */
import { apiFetch, getJson } from './api';
import type { FestivalId } from './data';
import { count } from './format';
import type { InsightsSource } from './insights';
import { fmtBucharest } from './time';

export interface EchoParams { hook_order: string[]; shot_beats: number; target_duration_s: number; official_share_at_drop: number }
export type EchoSetting = keyof EchoParams;

export interface EchoEvidence { setting: EchoSetting; groups: string[]; n: number; vs_overall: number | null; sentence: string }
export interface EchoProposal { version: number; params: EchoParams; evidence: EchoEvidence[]; simulated: boolean }

export interface EchoVersion {
  version: number;
  params: EchoParams;
  simulated: boolean;
  applied_by: { display_name: string | null } | null;
  applied_at: string | null;
  reverted_at: string | null;
}
export interface EchoState { active: EchoVersion; history: EchoVersion[] }

const postJson = (body: unknown): RequestInit => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

export const fetchEchoState = () => getJson<EchoState>('/api/staff/echo/params');

/** A new proposal from the chosen data; 409 not_enough_data when no group has enough clips to drive one. */
export async function proposeSettings(source: InsightsSource, festival: FestivalId | null): Promise<EchoProposal> {
  return (await apiFetch('/api/staff/echo/proposals', postJson({ source, festival }))).json();
}

export async function applyProposal(version: number): Promise<void> {
  await apiFetch(`/api/staff/echo/proposals/${version}/apply`, { method: 'POST' });
}

/** Back to the version that was active before; 409 nothing_to_revert when today's rules are already active. */
export async function revertSettings(): Promise<void> {
  await apiFetch('/api/staff/echo/revert', { method: 'POST' });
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
  hook_order: (params) => params.hook_order.map((moment) => MOMENT[moment] ?? moment).join(' › '),
  shot_beats: (params) => count(params.shot_beats, 'bătaie', 'bătăi'),
  target_duration_s: (params) => `${params.target_duration_s} s`,
  official_share_at_drop: (params) => `cel mult ${Math.round(params.official_share_at_drop * 100)}%`,
};

export const settingText = (setting: EchoSetting, params: EchoParams) => VALUE_TEXT[setting](params);

export const versionName = (version: number) => (version === 0 ? 'Versiunea 0 · regulile de azi' : `Versiunea ${version}`);

/** Who applied a version and when, in the festival's time, and when it was reverted; null for today's rules. */
export function appliedText(version: EchoVersion): string | null {
  if (!version.applied_at) return null;
  const who = version.applied_by?.display_name ?? 'un membru al echipei';
  const reverted = version.reverted_at ? ` · anulată la ${fmtBucharest(version.reverted_at)}` : '';
  return `Aplicată de ${who} la ${fmtBucharest(version.applied_at)}${reverted}`;
}
