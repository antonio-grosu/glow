/** Minimal global store (no deps): the signed-in user, current festival skin, the clip being edited. */
import { useSyncExternalStore } from 'react';
import type { User } from './auth';
import type { ClipUpload } from './backend';
import type { FestivalId } from './data';

export interface AppState {
  user: User | null;
  authChecked: boolean;
  demo: boolean;
  festival: FestivalId;
  upload: ClipUpload | null;
}
let state: AppState = { user: null, authChecked: false, demo: false, festival: (sessionStorage.getItem('glow.festival') as FestivalId) || 'beachplease', upload: null };
const subs = new Set<() => void>();
export const getState = () => state;
/** What belongs to the signed-in fan: forgotten whenever the user changes (sign-out, a 401, another account). */
const PER_FAN: Pick<AppState, 'upload'> = { upload: null };
const userChanged = (p: Partial<AppState>) => 'user' in p && (p.user?.id ?? null) !== (state.user?.id ?? null);
export function setState(p: Partial<AppState>) {
  state = { ...state, ...(userChanged(p) && PER_FAN), ...p };
  sessionStorage.setItem('glow.festival', state.festival);
  subs.forEach((f) => f());
}
export function useStore<T>(sel: (s: AppState) => T): T {
  return useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => sel(state));
}
