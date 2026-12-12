// @ts-nocheck: main has no Vitest yet (FE-01, PR #12 adds it); without it `tsc --noEmit` cannot resolve 'vitest'.
// Remove this line once Vitest is on main, so the test is type-checked too.
import { describe, expect, it } from 'vitest';
import { HIDDEN_KEY, isMascotHidden, readFlag, seenKey, setMascotHidden, writeFlag } from './prefs';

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

  it('keeps "Ascunde-l pe Glow" for the open page even if the browser cannot store it', () => {
    setMascotHidden(true);
    expect(isMascotHidden()).toBe(true);
    setMascotHidden(false);
    expect(isMascotHidden()).toBe(false);
  });
});
