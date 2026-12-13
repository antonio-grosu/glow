/**
 * Which screen Glow may appear on, from what the page shows: plain functions, so they are easy to test.
 *
 * An allow-list: Glow appears only on the fan screens listed in placeFor. Every other screen (login, the session
 * check, upload, the studio's agents, staff, anything added later) gets no Glow until someone adds it on purpose.
 * Nor does a screen while a dialog is open over it (e.g. the perks celebration, which brings its own crab).
 */

export type GlowPlace = 'clips' | 'result' | 'perks' | 'crew';

/** An empty state on screen: no clips yet, no perk lit yet, no perks catalogue for the festival yet, no crew yet. */
export type EmptyState = 'clips' | 'perks' | 'perks-soon' | 'crew';

export interface OnScreen {
  /** the screen App.tsx shows (`.e-root[data-screen]`): it already knows who is signed in and who may open what */
  screen: string | null;
  /** the before/after videos are on screen (Result, also at the end of a studio run) */
  resultShown: boolean;
  /** the studio's agents are on screen (GLOW's core) */
  agentsShown: boolean;
  /** the result is a replay, not this clip's edit (Result's kicker says "simulat") */
  resultSimulated: boolean;
  /** a dialog is open (the app renders its dialogs only while they are open) */
  dialogShown: boolean;
  /** Clipurile mele's numbers are labelled "simulat" (the demo, placeholder clips, stats before TikTok) */
  clipsSimulated: boolean;
  /** Perks has loaded the fan's perks (the sky, the list or an empty state is on screen) */
  perksShown: boolean;
  /** the empty state the screen shows, if any */
  empty: EmptyState | null;
}

export const NOTHING_ON_SCREEN: OnScreen = {
  screen: null, resultShown: false, agentsShown: false, resultSimulated: false, dialogShown: false, clipsSimulated: false, perksShown: false, empty: null,
};

/** Best effort, from the screens' own markup and words: if they change, Glow only misses an empty state. */
function emptyOn(page: ParentNode): EmptyState | null {
  // Clipurile mele: the "Clip nou" card says "Niciun clip încă" only while the fan has no clips; with another filter
  // on (e.g. "Fără GLOW", which hides the cards) the "Toate" filter still counts them
  if (/niciun clip/i.test(page.querySelector('.clips-panel .card.new')?.textContent ?? '')) return 'clips';
  const all = page.querySelector('.clips-panel .filters button');
  if (all && /^\s*toate/i.test(all.textContent ?? '') && all.querySelector('i')?.textContent?.trim() === '0') return 'clips';
  const perks = page.querySelector('.perks-panel .crew-empty');
  if (perks) return /în curând/i.test(perks.textContent ?? '') ? 'perks-soon' : 'perks';
  // Crew: "Încă nu ești în niciun crew" (the other .crew-empty there, "Nu ești în acest crew", is an alert)
  if (page.querySelector('.crew-panel .crew-empty:not([role])')) return 'crew';
  return null;
}

/** What is on screen: App.tsx marks its root (`data-screen`, `data-result`, `data-core`); Result shows the pair;
 *  Clipurile mele labels its numbers. */
export function readPage(page: ParentNode = document): OnScreen {
  const root = page.querySelector('.e-root');
  return {
    screen: root?.getAttribute('data-screen') ?? null,
    resultShown: !!root?.hasAttribute('data-result') && !!page.querySelector('.result .pair'),
    agentsShown: !!root?.hasAttribute('data-core'),
    // best effort: if the markup changes, Glow still labels ECHO's numbers as simulated, it only skips the replay line
    resultSimulated: /simulat/i.test(page.querySelector('.result .r-left .kicker')?.textContent ?? ''),
    dialogShown: !!page.querySelector('[role="dialog"]:not([hidden]), [role="alertdialog"]:not([hidden]), dialog[open]'),
    clipsSimulated: /simulat/i.test(page.querySelector('.clips-panel .kpis')?.textContent ?? ''),
    perksShown: !!page.querySelector('.perks-panel .sky, .perks-panel .perk-list, .perks-panel .crew-empty'),
    empty: emptyOn(page),
  };
}

export const sameScreen = (a: OnScreen, b: OnScreen) =>
  a.screen === b.screen && a.resultShown === b.resultShown && a.agentsShown === b.agentsShown &&
  a.resultSimulated === b.resultSimulated && a.dialogShown === b.dialogShown && a.clipsSimulated === b.clipsSimulated &&
  a.perksShown === b.perksShown && a.empty === b.empty;

export function placeFor(s: OnScreen): GlowPlace | null {
  if (s.agentsShown || s.dialogShown) return null;                      // never over the studio's agents or a dialog
  if (s.screen === 'clips') return 'clips';
  if (s.screen === 'perks' && s.perksShown) return 'perks';            // once the perks have loaded
  if (s.screen === 'crew' && s.empty === 'crew') return 'crew';        // only the empty state: a crew's screen is busy
  if ((s.screen === 'result' || s.screen === 'studio') && s.resultShown) return 'result';
  return null;
}
