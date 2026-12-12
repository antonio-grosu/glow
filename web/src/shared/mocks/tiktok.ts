/**
 * BE-08's demo mode before a server runs it: the connection block of GET /api/me and DELETE /api/tiktok. Connecting is
 * a page navigation to the server, which mocks cannot answer; set sessionStorage glow.mockTikTok to "1" to start as
 * connected to the demo account.
 */
import type { TikTokConnection } from '../tiktok';
import type { MockRoute } from '.';

const KEY = 'glow.mockTikTok';

export function mockTikTok(): TikTokConnection {
  const connected = sessionStorage.getItem(KEY) === '1';
  return { available: true, connected, display_name: connected ? 'GLOW demo (simulat)' : null, status: connected ? 'ok' : null, demo: true };
}

export const tiktokMocks: MockRoute[] = [
  { method: 'DELETE', path: '/api/tiktok', answer: () => { sessionStorage.removeItem(KEY); return { status: 204 }; } },
];
