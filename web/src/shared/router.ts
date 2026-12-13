/** Tiny hash router: #/login, #/reset/<token>, #/terms, #/clips, #/upload, #/studio/<clipId>, #/result/<clipId>, #/crew[/<id>], #/join/<code>, #/perks[/<perk id>], #/staff/<page>. Deep links make the screens easy to verify. */
import { useEffect, useState } from 'react';

export type Route = { name: 'login' | 'reset' | 'terms' | 'clips' | 'upload' | 'studio' | 'result' | 'crew' | 'join' | 'perks' | 'staff'; param?: string; choir?: string };
export function parse(hash: string): Route {
  const [, name, param] = hash.replace(/^#/, '').split('?')[0].split('/');
  const choir = new URLSearchParams(hash.split('?')[1] ?? '').get('choir');
  if ((name === 'studio' || name === 'result') && choir) return { name, param, choir };
  if (name === 'reset' || name === 'terms' || name === 'clips' || name === 'upload' || name === 'studio' || name === 'result' || name === 'crew' || name === 'join' || name === 'perks' || name === 'staff') return { name, param };
  return { name: 'login' };
}
/** The routes a signed-out visitor may open; any other route sends them to sign in. Not the same list as auth.ts's
 * SIGNED_OUT_ONLY: that one says which public routes a signed-in user is sent away from (only sign-in), so a reset
 * link and the terms open for everyone. */
export const PUBLIC_ROUTES: readonly Route['name'][] = ['login', 'reset', 'terms'];
export const isPublic = (route: Route) => PUBLIC_ROUTES.includes(route.name);
/** The query after the hash: #/clips?tiktok=connected → tiktok=connected. */
export const hashQuery = (hash: string) => new URLSearchParams(hash.split('?')[1] ?? '');
export const go = (path: string) => { if (location.hash !== `#${path}`) location.hash = path; };
export function useRoute() {
  const [r, setR] = useState(() => parse(location.hash));
  useEffect(() => { const f = () => setR(parse(location.hash)); addEventListener('hashchange', f); return () => removeEventListener('hashchange', f); }, []);
  return r;
}
