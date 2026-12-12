// @ts-nocheck: main has no Vitest yet (FE-01, PR #12 adds it); without it `tsc --noEmit` cannot resolve 'vitest'.
// Remove this line once Vitest is on main, so the test is type-checked too.
import { describe, expect, it } from 'vitest';
import { placeFor, screenOf } from './places';

const on = (route: string, extra = {}) => placeFor({ signedIn: true, route, resultShown: false, agentsShown: false, ...extra });

describe('where Glow appears', () => {
  it('picks the screen the way App.tsx does', () => {
    expect(screenOf(false, 'clips')).toBe('login');
    expect(screenOf(true, 'login')).toBe('clips');
    expect(screenOf(true, 'result')).toBe('result');
  });

  it('shows on Clipurile mele and on the result, also at the end of a studio run', () => {
    expect(on('clips')).toBe('clips');
    expect(on('login')).toBe('clips');   // signed in: the app shows Clipurile mele
    expect(on('result', { resultShown: true })).toBe('result');
    expect(on('studio', { resultShown: true })).toBe('result');
  });

  it('never shows signed out, over the agents, on staff, upload or a result that is not on screen yet', () => {
    expect(placeFor({ signedIn: false, route: 'clips', resultShown: false, agentsShown: false })).toBe(null);
    expect(on('studio')).toBe(null);
    expect(on('studio', { resultShown: true, agentsShown: true })).toBe(null);
    expect(on('result')).toBe(null);
    expect(on('upload')).toBe(null);
    expect(on('staff')).toBe(null);
    expect(on('perks')).toBe(null);      // not built yet: added on purpose when it is
  });
});
