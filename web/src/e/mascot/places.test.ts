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
    expect(readPage(document)).toEqual({ ...NOTHING_ON_SCREEN, screen: 'studio', resultShown: true, resultSimulated: true });
    document.querySelector('.e-root')!.setAttribute('data-core', '1');
    expect(readPage(document).agentsShown).toBe(true);
  });

  it('sees no result until the before/after pair is there, and nothing without the app', () => {
    document.body.innerHTML = '<div class="e-root" data-screen="result" data-result="1"><main class="e-screen"></main></div>';
    expect(readPage(document)).toEqual({ ...NOTHING_ON_SCREEN, screen: 'result' });
    document.body.innerHTML = '';
    expect(readPage(document)).toEqual(NOTHING_ON_SCREEN);
  });

  it("sees whether Clipurile mele's numbers are labelled simulat", () => {
    document.body.innerHTML = '<div class="e-root" data-screen="clips"><section class="clips-panel"><div class="kpis"><span>vizualizări <em>simulat</em></span></div></section></div>';
    expect(readPage(document).clipsSimulated).toBe(true);
    document.querySelector('.kpis em')!.remove();
    expect(readPage(document).clipsSimulated).toBe(false);
  });

  it('sees the empty states of Clipurile mele, Perks and Crew, from their own words', () => {
    document.body.innerHTML = '<div class="e-root" data-screen="clips"><section class="clips-panel"><div class="cards"><button class="card new"><b>Clip nou</b><span>Niciun clip încă</span></button></div></section></div>';
    expect(readPage(document).empty).toBe('clips');
    document.querySelector('.card.new span')!.textContent = 'Lansează-l pe orbită';
    expect(readPage(document).empty).toBe(null);
    // another filter on ("Fără GLOW" shows the followed posts, no cards): the "Toate" filter still counts the clips
    document.body.innerHTML = '<div class="e-root" data-screen="clips"><section class="clips-panel"><div class="filters"><button class="on">Toate<i>0</i></button><button>Fără GLOW<i>3</i></button></div></section></div>';
    expect(readPage(document).empty).toBe('clips');
    document.querySelector('.filters i')!.textContent = '2';
    expect(readPage(document).empty).toBe(null);

    document.body.innerHTML = '<div class="e-root" data-screen="perks"><section class="perks-panel"><p class="clips-state" role="status">Se încarcă perks-urile…</p></section></div>';
    expect(readPage(document)).toMatchObject({ perksShown: false, empty: null });
    document.querySelector('.perks-panel')!.innerHTML = '<p class="crew-empty">Încă nu ai stele aprinse. <button class="lnk">Clipurile mele</button></p><div class="sky"></div>';
    expect(readPage(document)).toMatchObject({ perksShown: true, empty: 'perks' });
    document.querySelector('.perks-panel')!.innerHTML = '<p class="crew-empty">Perks în curând.</p>';
    expect(readPage(document)).toMatchObject({ perksShown: true, empty: 'perks-soon' });
    document.querySelector('.perks-panel')!.innerHTML = '<div class="sky"></div>';
    expect(readPage(document)).toMatchObject({ perksShown: true, empty: null });

    document.body.innerHTML = '<div class="e-root" data-screen="crew"><section class="crew-panel"><p class="crew-empty">Încă nu ești în niciun crew.</p></section></div>';
    expect(readPage(document).empty).toBe('crew');
    document.querySelector('.crew-panel')!.innerHTML = '<p class="crew-empty" role="alert">Nu ești în acest crew.</p><ul class="crew-list"><li></li></ul>';
    expect(readPage(document).empty).toBe(null);
  });

  it('sees a dialog open over the screen (e.g. the perks celebration)', () => {
    document.body.innerHTML = '<div class="e-root" data-screen="clips"><div class="celebration" role="dialog" aria-modal="true"></div></div>';
    expect(readPage(document).dialogShown).toBe(true);
    document.querySelector('.celebration')!.remove();
    expect(readPage(document).dialogShown).toBe(false);
  });
});

describe('where Glow appears', () => {
  it('shows on Clipurile mele, on Perks once loaded, on an empty Crew and on the result, also at the end of a studio run', () => {
    expect(on('clips')).toBe('clips');
    expect(on('clips', { empty: 'clips' })).toBe('clips');
    expect(on('perks', { perksShown: true })).toBe('perks');
    expect(on('perks', { perksShown: true, empty: 'perks' })).toBe('perks');
    expect(on('perks', { perksShown: true, empty: 'perks-soon' })).toBe('perks');
    expect(on('crew', { empty: 'crew' })).toBe('crew');
    expect(on('result', { resultShown: true })).toBe('result');
    expect(on('studio', { resultShown: true })).toBe('result');
  });

  it('never shows signed out, during the session check, over the agents or a dialog, on staff, upload or a result not on screen yet', () => {
    expect(on('login')).toBe(null);
    expect(on('boot')).toBe(null);       // FE-01: before the session is known, and where the role may not go
    expect(placeFor(NOTHING_ON_SCREEN)).toBe(null);
    expect(on('studio')).toBe(null);
    expect(on('studio', { resultShown: true, agentsShown: true })).toBe(null);
    expect(on('clips', { agentsShown: true })).toBe(null);
    expect(on('clips', { dialogShown: true })).toBe(null);
    expect(on('result', { resultShown: true, dialogShown: true })).toBe(null);
    expect(on('result')).toBe(null);
    expect(on('upload')).toBe(null);
    expect(on('staff')).toBe(null);
    expect(on('perks')).toBe(null);      // the perks are still loading
    expect(on('perks', { perksShown: true, dialogShown: true })).toBe(null);   // the celebration has its own crab
    expect(on('crew')).toBe(null);       // a crew's own screen is busy: only the empty state
    expect(on('crew', { empty: 'crew', dialogShown: true })).toBe(null);
    expect(on('join')).toBe(null);
    expect(on('terms')).toBe(null);      // FE-16: the terms gate, before anything else, and the terms page
  });
});
