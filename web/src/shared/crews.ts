/**
 * Crews (BE-10, US-08): friends who put their videos of the same night together. Create one, share its invite, join
 * one through the invite link or its code, leave it. At most 8 members; members only ever see display names.
 */
import { apiFetch, getJson } from './api';
import type { FestivalId } from './data';

export interface CrewMember { user_id: string; display_name: string; is_owner: boolean; joined_at: string }

export interface Crew {
  id: string;
  name: string;
  festival: FestivalId;
  owner_id: string;
  invite_code: string;
  invite_url: string;
  members: CrewMember[];
  member_limit: number;
  created_at: string;
}

export interface InvitePreview { name: string; festival: FestivalId; member_count: number; is_member: boolean }

export const MAX_NAME_CHARS = 40;
export const MEMBER_LIMIT = 8;
const CODE_LENGTH = 8;
const CODE = /^[ABCDEFGHJKMNPQRSTUVWXYZ23456789]+$/;

const postJson = (body: unknown): RequestInit => ({ method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });

export function nameProblem(name: string): string | null {
  const length = [...name.trim()].length;
  return length >= 1 && length <= MAX_NAME_CHARS ? null : `Numele are între 1 și ${MAX_NAME_CHARS} de caractere.`;
}

/** A typed code as the server keeps it ("k7q2-9mzd" → "K7Q29MZD"), or null when it cannot be an invite code. */
export function normalizeCode(raw: string): string | null {
  const code = raw.replace(/[\s-]/g, '').toUpperCase();
  return code.length === CODE_LENGTH && CODE.test(code) ? code : null;
}

export const showCode = (code: string) => `${code.slice(0, 4)}-${code.slice(4)}`;

export const fetchCrews = async () => (await getJson<{ groups: Crew[] }>('/api/groups')).groups;

export async function createCrew(name: string, festival: FestivalId): Promise<Crew> {
  return (await apiFetch('/api/groups', postJson({ name: name.trim(), festival }))).json();
}

export const previewInvite = (code: string) => getJson<InvitePreview>(`/api/groups/invite/${encodeURIComponent(code)}`);

export async function joinCrew(code: string): Promise<Crew> {
  return (await apiFetch('/api/groups/join', postJson({ invite_code: code }))).json();
}

export async function leaveCrew(id: string): Promise<void> {
  await apiFetch(`/api/groups/${encodeURIComponent(id)}/members/me`, { method: 'DELETE' });
}

export const inviteLink = (crew: Pick<Crew, 'invite_url'>) => new URL(crew.invite_url, location.origin).href;

export type ShareOutcome = 'shared' | 'copied' | 'cancelled' | 'manual';

/** The phone's share sheet; without one, the link is copied; without a clipboard, the fan copies it by hand. */
export async function shareInvite(crew: Pick<Crew, 'name' | 'invite_code' | 'invite_url'>): Promise<ShareOutcome> {
  const url = inviteLink(crew);
  if (navigator.share) {
    try {
      await navigator.share({ title: `Crew-ul ${crew.name}`, text: `Intră în crew-ul meu din GLOW. Codul: ${crew.invite_code}`, url });
      return 'shared';
    } catch (error) {
      if (error instanceof DOMException && error.name === 'AbortError') return 'cancelled';
    }
  }
  try {
    await navigator.clipboard.writeText(url);
    return 'copied';
  } catch {
    return 'manual';
  }
}

/** What leaving means for this member: the crew goes on, passes to the longest-standing member, or is deleted. */
export function leaveWarning(crew: Pick<Crew, 'members'>, userId: string): string {
  if (crew.members.length <= 1) return 'Ești ultimul membru: crew-ul și videoclipurile lui se șterg.';
  const owner = crew.members.find((member) => member.is_owner)?.user_id === userId;
  const base = 'Videoclipurile pe care le-ai pus în crew sunt scoase din el.';
  return owner ? `${base} Ești proprietarul: crew-ul trece la membrul cel mai vechi.` : base;
}
