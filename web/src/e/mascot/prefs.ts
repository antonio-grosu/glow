/**
 * What Glow remembers: "Ascunde-l pe Glow" and the first-run tips already seen, in localStorage under `glow.` keys;
 * the other lines the fan closed (an empty state's hint, the Perks hello) for this tab's session, in sessionStorage.
 * Every read and write is wrapped in try/catch, and all are kept in memory too: with storage blocked (private mode,
 * full, disabled by policy) they hold for the open page and no screen ever breaks.
 */
import { useSyncExternalStore } from 'react';

export const HIDDEN_KEY = 'glow.mascot.hidden';
/** The flag that says a set of tips was seen (finished, skipped, or Glow hidden while they showed). */
export const seenKey = (id: string) => `glow.mascot.seen.${id}`;
/** The flag that says the fan closed the line `id` in this tab's session. */
export const saidKey = (id: string) => `glow.mascot.said.${id}`;

type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

function local(): Store | null {
  try { return window.localStorage; } catch { return null; }   // reading the property itself can throw
}

function session(): Store | null {
  try { return window.sessionStorage; } catch { return null; }
}

/** A flag is on when it is stored as "1"; anything else (missing, unreadable) is off. */
export function readFlag(key: string, store: Store | null = local()): boolean {
  try { return store?.getItem(key) === '1'; } catch { return false; }
}

/** Stores the flag; returns false when the browser would not keep it. */
export function writeFlag(key: string, on: boolean, store: Store | null = local()): boolean {
  try {
    if (!store) return false;
    if (on) store.setItem(key, '1'); else store.removeItem(key);
    return true;
  } catch { return false; }
}

// what was seen or closed in this page, so it does not come back on the next visit when storage is blocked
const seen = new Set<string>();
const said = new Set<string>();
// the host reads these while it renders: it subscribes, so a change renders it again (useMascotMemory)
let memory = 0;
const memorySubs = new Set<() => void>();
const remembered = () => { memory++; memorySubs.forEach((f) => f()); };

/** True once the tips `id` were seen in this browser (or in this page, when it cannot store anything). */
export function wasSeen(id: string, store: Store | null = local()): boolean {
  return seen.has(id) || readFlag(seenKey(id), store);
}

export function markSeen(id: string, store: Store | null = local()) {
  seen.add(id);
  writeFlag(seenKey(id), true, store);
  remembered();
}

/** True once the fan closed the line `id` in this tab's session (or in this page, when it cannot store anything). */
export function wasSaid(id: string, store: Store | null = session()): boolean {
  return said.has(id) || readFlag(saidKey(id), store);
}

export function markSaid(id: string, store: Store | null = session()) {
  said.add(id);
  writeFlag(saidKey(id), true, store);
  remembered();
}

/** Renders the caller again whenever Glow remembers something new (markSeen, markSaid). */
export function useMascotMemory(): number {
  return useSyncExternalStore((f) => { memorySubs.add(f); return () => { memorySubs.delete(f); }; }, () => memory);
}

/** Forgets what is kept in memory (storage is left alone): for tests, between cases. */
export function forgetMascotMemory() {
  seen.clear();
  said.clear();
  hidden = null;
  remembered();
}

// "Ascunde-l pe Glow": one value for every place Glow appears, kept in memory too, so it holds without storage
let hidden: boolean | null = null;
const subs = new Set<() => void>();
const notify = () => subs.forEach((f) => f());

export function isMascotHidden(store: Store | null = local()): boolean {
  if (hidden === null) hidden = readFlag(HIDDEN_KEY, store);
  return hidden;
}

export function setMascotHidden(on: boolean, store: Store | null = local()) {
  hidden = on;
  writeFlag(HIDDEN_KEY, on, store);
  notify();
}

function subscribe(f: () => void) {
  subs.add(f);
  // another tab changed it
  const onStorage = (e: StorageEvent) => { if (e.key === HIDDEN_KEY || e.key === null) { hidden = null; notify(); } };
  window.addEventListener('storage', onStorage);
  return () => { subs.delete(f); window.removeEventListener('storage', onStorage); };
}

/** True while the fan has hidden Glow. */
export function useMascotHidden(): boolean {
  return useSyncExternalStore(subscribe, () => isMascotHidden());
}
