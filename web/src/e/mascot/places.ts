/**
 * Which screen Glow may appear on: a plain function of what is on screen, so it is easy to test.
 *
 * An allow-list: Glow appears only on the fan screens listed here. Every other screen (login, upload, the studio's
 * agents, staff, anything added later) gets no Glow until someone adds it on purpose.
 */

export type GlowPlace = 'clips' | 'result';

export interface OnScreen {
  signedIn: boolean;
  /** the hash route's name (shared/router.ts) */
  route: string;
  /** the before/after videos are on screen (Result, also at the end of a studio run) */
  resultShown: boolean;
  /** the studio's agents are on screen (GLOW's core) */
  agentsShown: boolean;
}

/** The screen the app shows for a route, the way App.tsx picks it (signed out: login; signed in: never login). */
export function screenOf(signedIn: boolean, route: string): string {
  if (!signedIn) return 'login';
  return route === 'login' ? 'clips' : route;
}

export function placeFor(s: OnScreen): GlowPlace | null {
  const screen = screenOf(s.signedIn, s.route);
  if (s.agentsShown) return null;                                       // never over the studio's agents
  if (screen === 'clips') return 'clips';
  if ((screen === 'result' || screen === 'studio') && s.resultShown) return 'result';
  return null;
}
