/**
 * Glow's two remembered choices, in localStorage under `glow.` keys: "Ascunde-l pe Glow" and which first-run tips
 * this browser has already seen. Every read and write is wrapped in try/catch, and both are kept in memory too: with
 * storage blocked (private mode, full, disabled by policy) they hold for the open page and no screen ever breaks.
 */
import { useSyncExternalStore } from 'react';

export const HIDDEN_KEY = 'glow.mascot.hidden';
/** The flag that says a set of tips was seen (finished, skipped, or Glow hidden while they showed). */
export const seenKey = (id: string) => `glow.mascot.seen.${id}`;

type Store = Pick<Storage, 'getItem' | 'setItem' | 'removeItem'>;

function local(): Store | null {
  try { return window.localStorage; } catch { return null; }   // reading the property itself can throw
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

// tips seen in this page, so they do not come back on the next visit to the screen when storage is blocked
const seen = new Set<string>();

/** True once the tips `id` were seen in this browser (or in this page, when it cannot store anything). */
export function wasSeen(id: string, store: Store | null = local()): boolean {
  return seen.has(id) || readFlag(seenKey(id), store);
}

export function markSeen(id: string, store: Store | null = local()) {
  seen.add(id);
  writeFlag(seenKey(id), true, store);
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
