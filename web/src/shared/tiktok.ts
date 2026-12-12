/**
 * TikTok connect (BE-08, US-06). For now the server only has a labelled DEMO connection: "Conectează TikTok" links the
 * fan to a dummy account ("GLOW demo (simulat)"). While connected, the fan's posts come with `demo_verified` and their
 * stats with `demo_tiktok`: shown as "verificat · DEMO" and "TikTok · DEMO", the numbers still simulated. Nothing of it
 * is trusted (perks, staff, ECHO); the real connect will set `verified` and real "tiktok" numbers instead.
 */
import { apiFetch } from './api';
import type { Post } from './posts';

export interface TikTokConnection {
  available: boolean;
  connected: boolean;
  display_name: string | null;
  status: 'ok' | 'expired' | null;
  demo: boolean;
}

export const CONNECT_URL = '/api/tiktok/connect';

/** "Conectează TikTok": the whole page goes to the server, which sends the fan back to #/clips?tiktok=… */
export const startConnect = () => location.assign(CONNECT_URL);

export async function disconnectTikTok(): Promise<void> {
  await apiFetch('/api/tiktok', { method: 'DELETE' });
}

const REASONS: Record<string, string> = {
  token_exchange_failed: 'TikTok nu a putut confirma conectarea. Încearcă din nou.',
  state_mismatch: 'Conectarea nu a putut fi verificată. Încearcă din nou.',
  scope_denied: 'Fără permisiunea de a citi videoclipurile, GLOW nu se poate conecta.',
  account_taken: 'Contul TikTok e deja conectat la alt cont GLOW.',
};

export type ReturnNote = { kind: 'ok' | 'info' | 'error'; text: string };

/** What the fan sees on coming back from "Conectează TikTok" (the ?tiktok=… after the hash), or null. */
export function returnNote(query: URLSearchParams, connection: TikTokConnection | null): ReturnNote | null {
  const outcome = query.get('tiktok');
  if (outcome === 'connected') {
    const name = connection?.display_name;
    return { kind: 'ok', text: name ? `TikTok conectat ca ${name}${connection?.demo ? ' · DEMO' : ''}` : 'TikTok conectat' };
  }
  if (outcome === 'cancelled') return { kind: 'info', text: 'Conectarea a fost anulată.' };
  if (outcome === 'error') return { kind: 'error', text: REASONS[query.get('reason') ?? ''] ?? 'Conectarea la TikTok nu a reușit. Încearcă din nou.' };
  return null;
}

/** "verificat" or why not, for a linked post. */
export function verification(post: Pick<Post, 'verified' | 'demo_verified'>, connection: TikTokConnection | null): string {
  if (post.verified) return 'verificat';
  if (post.demo_verified) return 'verificat · DEMO, nu e o verificare reală';
  if (!connection?.connected) return 'neverificat · conectează TikTok ca să-l verifici';
  if (connection.demo) return 'neverificat · conectarea DEMO nu verifică postări';
  return 'neverificat · nu e pe contul tău TikTok conectat';
}
