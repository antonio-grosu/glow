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
/** Who the upload belongs to. A signed-out screen never shows it (every route with an upload needs a user), so after
 * a 401 the same fan signs back in to their run; any other account that signs in finds it gone. */
let uploadOwner: string | null = null;
export function setState(p: Partial<AppState>) {
  state = { ...state, ...p };
  if ('upload' in p) uploadOwner = state.user?.id ?? null;
  else if (state.upload && state.user && state.user.id !== uploadOwner) state = { ...state, upload: null };
  sessionStorage.setItem('glow.festival', state.festival);
  subs.forEach((f) => f());
}
export function useStore<T>(sel: (s: AppState) => T): T {
  return useSyncExternalStore((f) => { subs.add(f); return () => subs.delete(f); }, () => sel(state));
}
