import { Component, useEffect, useState, type ReactNode } from 'react';
import { resultScript, SCRIPTS } from '../../shared/mascot-copy';
import { useRoute } from '../../shared/router';
import { MascotSpot, type Layout } from './MascotSpot';
import { NOTHING_ON_SCREEN, placeFor, readPage, sameScreen, type OnScreen } from './places';

/**
 * What the page shows, kept up to date. App.tsx's root attributes are watched everywhere (cheap: three attributes);
 * the whole tree only where a result can appear (the result and studio screens), to see the before/after pair.
 */
function usePage(): OnScreen {
  const [page, setPage] = useState<OnScreen>(NOTHING_ON_SCREEN);
  const deep = page.screen === 'result' || page.screen === 'studio';
  useEffect(() => {
    let raf = 0;
    const check = () => { raf = 0; const p = readPage(); setPage((prev) => (sameScreen(prev, p) ? prev : p)); };
    const later = () => { if (!raf) raf = requestAnimationFrame(check); };
    const mo = new MutationObserver(later);
    mo.observe(document.getElementById('root') ?? document.body, {
      subtree: true, attributes: true, attributeFilter: ['data-screen', 'data-result', 'data-core'], childList: deep,
    });
    check();
    return () => { mo.disconnect(); cancelAnimationFrame(raf); };
  }, [deep]);
  return page;
}

/** On the result: the crab with its bubble beside it; where that would cover the videos, a smaller crab and bubble. */
const RESULT_LAYOUTS: readonly Layout[] = [{}, { size: 64, compact: true }];

/**
 * Glow across the app, mounted once next to <App /> in main.tsx, so no screen file changes. From the screen App.tsx
 * shows and what is on the page it picks the place (places.ts) and what Glow says there:
 *
 * - Clipurile mele: three first-run tips, the first time this browser opens it; standing on the "Sonde active"
 *   panel; the bubble never covers the clips or the heading (narrower, slid left, where the window is small);
 *   while Glow is hidden, a small "Arată-l pe Glow" link in its place (only here).
 * - The result (before / after): a line about the edit, then that ECHO's numbers are simulated; the bubble beside
 *   the crab in the bottom-left corner, or a smaller crab and bubble. Glow never covers the videos or the agents'
 *   report: where even the small one would (phones, narrow or short windows), it stays away.
 * - Nothing on login, the session check, upload, the studio's agents, staff or any other screen.
 *
 * Drop-ins for screens that are not built yet: add a place in places.ts and one line here, e.g. on Perks (FE-07)
 * `<MascotSpot place="perks" lines={[LINES.noPerks]} />`, Crew `lines={[LINES.noCrew]}`, the empty Clipurile mele
 * (FE-03) `lines={[LINES.noClips]}`.
 */
function Host() {
  const route = useRoute();
  const page = usePage();
  const place = placeFor(page);

  if (place === 'clips') {
    return (
      <MascotSpot key="clips" place="clips" lines={SCRIPTS.clipsFirstRun} tips once="clips-tips" standOn=".probes-legend"
        avoid={['.clips-panel', '.orbit-note']} offerShow />
    );
  }
  if (place === 'result') {
    return (
      <MascotSpot key={`result:${route.name}:${route.param ?? ''}`} place="result" lines={resultScript(page.resultSimulated)}
        beside layouts={RESULT_LAYOUTS} avoid={['.pair', '.r-left']} />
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
