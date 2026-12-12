import { Component, useEffect, useState, type ReactNode } from 'react';
import { clipsScript, LINES, resultScript, type MascotLine } from '../../shared/mascot-copy';
import { useRoute } from '../../shared/router';
import { useStore } from '../../shared/store';
import { useGlowLevel } from './level';
import { MascotSpot, type Layout } from './MascotSpot';
import { NOTHING_ON_SCREEN, placeFor, readPage, sameScreen, type EmptyState, type OnScreen } from './places';
import { wasSeen } from './prefs';

const CLIPS_TIPS = 'clips-tips';

/**
 * What the page shows, kept up to date: App.tsx's root attributes, and elements coming and going (the before/after
 * pair, a dialog). Checked at most once a frame; a check is a handful of selectors.
 */
function usePage(): OnScreen {
  const [page, setPage] = useState<OnScreen>(NOTHING_ON_SCREEN);
  useEffect(() => {
    let raf = 0;
    const check = () => { raf = 0; const p = readPage(); setPage((prev) => (sameScreen(prev, p) ? prev : p)); };
    const later = () => { if (!raf) raf = requestAnimationFrame(check); };
    const mo = new MutationObserver(later);
    mo.observe(document.body, {                         // the body: dialogs may be portals outside #root
      subtree: true, childList: true, attributes: true, attributeFilter: ['data-screen', 'data-result', 'data-core'],
    });
    check();
    return () => { mo.disconnect(); cancelAnimationFrame(raf); };
  }, []);
  return page;
}

/** On the result: the crab with its bubble beside it; where that would cover the videos, a smaller crab and bubble. */
const RESULT_LAYOUTS: readonly Layout[] = [{}, { size: 64, compact: true }];
/** On Perks, between the quests and the sky: the same two. */
const PERKS_LAYOUTS = RESULT_LAYOUTS;

const CLIPS_AVOID = ['.clips-panel', '.orbit-note'];
const PERKS_AVOID = ['.perks-panel', '.orbit-note', '.quests-panel', '.perk-detail'];
const CREW_AVOID = ['.crew-panel', '.orbit-note', '.crew-detail'];

/** What Glow says on Perks: the empty states, else hello. */
const perksLines = (empty: EmptyState | null): readonly MascotLine[] =>
  empty === 'perks' ? [LINES.noPerks] : empty === 'perks-soon' ? [LINES.perksSoon] : [LINES.perksHello];

/**
 * Glow across the app, mounted once next to <App /> in main.tsx, so no screen file changes. From the screen App.tsx
 * shows and what is on the page it picks the place (places.ts) and what Glow says there. The crab's sea glow
 * shines as bright as the fan's glow level (FE-19) everywhere.
 *
 * - Clipurile mele: three first-run tips, the first time this browser opens it (the last one about the numbers
 *   there: simulated, or how to get them); after them, while the fan has no clips, what to do first. Standing on
 *   the "Sonde active" panel; the bubble never covers the clips or the heading (narrower, slid left, where the window
 *   is small); while Glow is hidden, a small "Arată-l pe Glow" link in its place (only here, the fan's home).
 * - Perks: hello (its light is the glow level), or what lights the first star, or that perks come soon; in the
 *   corner between the quests and the sky, never over them, the heading or a perk's details.
 * - Crew, while the fan has none: what to do first, in the corner under the heading.
 * - The result (before / after): a line about the edit, then that ECHO's numbers are simulated; the bubble beside
 *   the crab in the bottom-left corner, or a smaller crab and bubble. Glow never covers the videos or the agents'
 *   report: where even the small one would (phones, tablets, windows as small as 1024×768 or 1280×680), it stays
 *   away: the videos come first.
 * - Nothing on login, the session check, upload, the studio's agents, a crew's own screen, staff or any other
 *   screen, nor while a dialog is open (e.g. FE-07's perks celebration, which has its own crab): it waits.
 */
function Host() {
  const route = useRoute();
  const page = usePage();
  const place = placeFor(page);
  const userId = useStore((s) => s.user?.id ?? null);
  const key = place === 'result' ? `result:${route.name}:${route.param ?? ''}` : `${place}:${page.empty ?? ''}`;
  const glow = useGlowLevel(place ? userId : null, key);

  if (place === 'clips') {
    if (page.empty === 'clips' && wasSeen(CLIPS_TIPS)) {
      return <MascotSpot key={key} place="clips" lines={[LINES.noClips]} standOn=".probes-legend" avoid={CLIPS_AVOID} offerShow glow={glow} />;
    }
    return (
      <MascotSpot key="clips" place="clips" lines={clipsScript(page.clipsSimulated)} tips once={CLIPS_TIPS} standOn=".probes-legend"
        avoid={CLIPS_AVOID} offerShow glow={glow} />
    );
  }
  if (place === 'perks') {
    return <MascotSpot key={key} place="perks" lines={perksLines(page.empty)} beside layouts={PERKS_LAYOUTS} avoid={PERKS_AVOID} glow={glow} />;
  }
  if (place === 'crew') {
    return <MascotSpot key={key} place="crew" lines={[LINES.noCrew]} avoid={CREW_AVOID} glow={glow} />;
  }
  if (place === 'result') {
    return (
      <MascotSpot key={key} place="result" lines={resultScript(page.resultSimulated)} beside layouts={RESULT_LAYOUTS}
        avoid={['.pair', '.r-left']} glow={glow} />
    );
  }
  return null;
}

/** Glow is decoration: if anything in it fails, it disappears and the app carries on (React would otherwise
 *  unmount the whole root, App included). */
class Quiet extends Component<{ children: ReactNode }, { failed: boolean }> {
  state = { failed: false };
  static getDerivedStateFromError() { return { failed: true }; }
  render() { return this.state.failed ? null : this.props.children; }
}

export function MascotHost() {
  return <Quiet><Host /></Quiet>;
}
