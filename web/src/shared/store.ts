/** Minimal global store (no deps): signed-in user, current festival skin, the clip being edited. */
import { useSyncExternalStore } from 'react';
import type { FestivalId } from './data';

export interface AppState { signedIn: boolean; festival: FestivalId; selected: string | null; localFile: string | null; localName: string | null }
let state: AppState = { signedIn: sessionStorage.getItem('glow.signedIn') === '1', festival: (sessionStorage.getItem('glow.festival') as FestivalId) || 'beachplease', selected: null, localFile: null, localName: null };
const subs = new Set<() => void>();
export const getState = () => state;
export function setState(p: Partial<AppState>) {
  state = { ...state, ...p };
  sessionStorage.setItem('glow.signedIn', state.signedIn ? '1' : '0');
  sessionStorage.setItem('glow.festival', state.festival);
  subs.forEach((f) => f());
}
export function useStore<T>(sel: (s: AppState) => T): T {
  return useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => sel(state));
}
