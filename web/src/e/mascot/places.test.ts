// @ts-nocheck: main has no Vitest yet (FE-01, PR #12 adds it); without it `tsc --noEmit` cannot resolve 'vitest'.
// Remove this line once Vitest is on main, so the test is type-checked too.
// @vitest-environment jsdom
import { afterEach, describe, expect, it } from 'vitest';
import { NOTHING_ON_SCREEN, placeFor, readPage } from './places';

const on = (screen: string, extra = {}) => placeFor({ ...NOTHING_ON_SCREEN, screen, ...extra });

describe('what is on screen, read from the page', () => {
  afterEach(() => { document.body.innerHTML = ''; });

  it("takes the screen from App.tsx's root, and sees the result, the agents and a replay", () => {
    document.body.innerHTML = `
      <div id="root"><div class="e-root" data-screen="studio" data-result="1">
        <main class="e-screen"><div class="result"><div class="r-left"><span class="kicker">Misiune încheiată · simulat</span></div>
        <div class="pair"></div></div></main>
      </div></div>`;
    expect(readPage(document)).toEqual({ screen: 'studio', resultShown: true, agentsShown: false, resultSimulated: true });
    document.querySelector('.e-root')!.setAttribute('data-core', '1');
    expect(readPage(document).agentsShown).toBe(true);
  });

  it('sees no result until the before/after pair is there, and nothing without the app', () => {
    document.body.innerHTML = '<div class="e-root" data-screen="result" data-result="1"><main class="e-screen"></main></div>';
    expect(readPage(document)).toEqual({ screen: 'result', resultShown: false, agentsShown: false, resultSimulated: false });
    document.body.innerHTML = '';
    expect(readPage(document)).toEqual(NOTHING_ON_SCREEN);
  });
});

describe('where Glow appears', () => {
  it('shows on Clipurile mele and on the result, also at the end of a studio run', () => {
    expect(on('clips')).toBe('clips');
    expect(on('result', { resultShown: true })).toBe('result');
    expect(on('studio', { resultShown: true })).toBe('result');
  });

  it('never shows signed out, during the session check, over the agents, on staff, upload or a result not on screen yet', () => {
    expect(on('login')).toBe(null);
    expect(on('boot')).toBe(null);       // FE-01: before the session is known, and where the role may not go
    expect(placeFor(NOTHING_ON_SCREEN)).toBe(null);
    expect(on('studio')).toBe(null);
    expect(on('studio', { resultShown: true, agentsShown: true })).toBe(null);
    expect(on('clips', { agentsShown: true })).toBe(null);
    expect(on('result')).toBe(null);
    expect(on('upload')).toBe(null);
    expect(on('staff')).toBe(null);
    expect(on('perks')).toBe(null);      // not built yet: added on purpose when it is
  });
});
