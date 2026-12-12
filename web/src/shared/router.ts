/** Tiny hash router: #/login, #/clips, #/upload, #/studio/<clipId>, #/result/<clipId>, #/crew[/<id>], #/join/<code>, #/perks[/<perk id>], #/staff/<page>. Deep links make the screens easy to verify. */
import { useEffect, useState } from 'react';

export type Route = { name: 'login' | 'clips' | 'upload' | 'studio' | 'result' | 'crew' | 'join' | 'perks' | 'staff'; param?: string };
export function parse(hash: string): Route {
  const [, name, param] = hash.replace(/^#/, '').split('?')[0].split('/');
  if (name === 'clips' || name === 'upload' || name === 'studio' || name === 'result' || name === 'crew' || name === 'join' || name === 'perks' || name === 'staff') return { name, param };
  return { name: 'login' };
}
/** The query after the hash: #/clips?tiktok=connected → tiktok=connected. */
export const hashQuery = (hash: string) => new URLSearchParams(hash.split('?')[1] ?? '');
export const go = (path: string) => { if (location.hash !== `#${path}`) location.hash = path; };
export function useRoute() {
  const [r, setR] = useState(() => parse(location.hash));
  useEffect(() => { const f = () => setR(parse(location.hash)); addEventListener('hashchange', f); return () => removeEventListener('hashchange', f); }, []);
  return r;
}
