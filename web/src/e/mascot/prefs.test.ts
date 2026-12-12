import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { forgetMascotMemory, HIDDEN_KEY, isMascotHidden, markSaid, markSeen, readFlag, saidKey, seenKey, setMascotHidden, wasSaid, wasSeen, writeFlag } from './prefs';

const memory = () => {
  const m = new Map<string, string>();
  return { getItem: (k: string) => m.get(k) ?? null, setItem: (k: string, v: string) => void m.set(k, v), removeItem: (k: string) => void m.delete(k), m };
};
const broken = { getItem: () => { throw new Error('blocked'); }, setItem: () => { throw new Error('full'); }, removeItem: () => { throw new Error('blocked'); } };

describe("Glow's flags in localStorage", () => {
  it('uses glow. keys', () => {
    expect(HIDDEN_KEY.startsWith('glow.')).toBe(true);
    expect(seenKey('clips-tips')).toBe('glow.mascot.seen.clips-tips');
  });

  it('writes "1", reads it back, and removes it when turned off', () => {
    const s = memory();
    expect(readFlag('glow.x', s)).toBe(false);
    expect(writeFlag('glow.x', true, s)).toBe(true);
    expect(s.m.get('glow.x')).toBe('1');
    expect(readFlag('glow.x', s)).toBe(true);
    writeFlag('glow.x', false, s);
    expect(s.m.has('glow.x')).toBe(false);
  });

  it('never throws when storage is blocked or missing', () => {
    expect(readFlag('glow.x', broken)).toBe(false);
    expect(writeFlag('glow.x', true, broken)).toBe(false);
    expect(readFlag('glow.x', null)).toBe(false);
    expect(writeFlag('glow.x', true, null)).toBe(false);
  });
});

describe("lines the fan closed, for this tab's session", () => {
  afterEach(() => forgetMascotMemory());

  it('are stored under glow. keys in the store given (sessionStorage by default)', () => {
    const s = memory();
    expect(saidKey('perks-hello')).toBe('glow.mascot.said.perks-hello');
    expect(wasSaid('perks-hello', s)).toBe(false);
    markSaid('perks-hello', s);
    expect(s.m.get('glow.mascot.said.perks-hello')).toBe('1');
    expect(wasSaid('perks-hello', memory())).toBe(true);     // remembered in the page too, even with an empty store
    expect(wasSaid('no-crew', s)).toBe(false);
  });

  it('are remembered for the open page when storage is blocked', () => {
    markSaid('no-clips', broken);
    expect(wasSaid('no-clips', broken)).toBe(true);
    forgetMascotMemory();
    expect(wasSaid('no-clips', broken)).toBe(false);
  });
});

describe('with the browser blocking storage (reading window.localStorage throws)', () => {
  const g = globalThis as { window?: object };
  const hadWindow = 'window' in g;
  let saved: PropertyDescriptor | undefined;
  beforeEach(() => {
    if (!hadWindow) g.window = {};
    saved = Object.getOwnPropertyDescriptor(g.window, 'localStorage');
    Object.defineProperty(g.window, 'localStorage', { configurable: true, get: () => { throw new Error('SecurityError'); } });
  });
  afterEach(() => {
    if (saved) Object.defineProperty(g.window, 'localStorage', saved); else delete (g.window as Record<string, unknown>).localStorage;
    if (!hadWindow) delete g.window;
  });

  it('stores nothing and never throws', () => {
    expect(writeFlag('glow.x', true)).toBe(false);
    expect(readFlag('glow.x')).toBe(false);
  });

  it('keeps "Ascunde-l pe Glow" for the open page', () => {
    setMascotHidden(true);
    expect(isMascotHidden()).toBe(true);
    setMascotHidden(false);
    expect(isMascotHidden()).toBe(false);
  });

  it('does not repeat tips already seen in the open page', () => {
    expect(wasSeen('blocked-tips')).toBe(false);
    markSeen('blocked-tips');
    expect(readFlag(seenKey('blocked-tips'))).toBe(false);   // not stored ...
    expect(wasSeen('blocked-tips')).toBe(true);              // ... but remembered
    expect(wasSeen('other-tips')).toBe(false);
  });
});
