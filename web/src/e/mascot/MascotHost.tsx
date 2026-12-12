import { useEffect, useState } from 'react';
import { resultScript, SCRIPTS } from '../../shared/mascot-copy';
import { useRoute } from '../../shared/router';
import { useStore } from '../../shared/store';
import { MascotSpot } from './MascotSpot';
import { placeFor } from './places';

/** Which way the screen is, read from the page: App.tsx marks the root, Result shows the before/after pair. */
interface Seen { resultShown: boolean; agentsShown: boolean; resultSimulated: boolean }
const NOTHING: Seen = { resultShown: false, agentsShown: false, resultSimulated: false };

function look(): Seen {
  const root = document.querySelector('.e-root');
  return {
    resultShown: !!root?.hasAttribute('data-result') && !!document.querySelector('.result .pair'),
    agentsShown: !!root?.hasAttribute('data-core'),
    // Result's kicker ends in "· simulat" when the run was replayed rather than run by the backend (best effort:
    // if the markup changes, Glow still labels ECHO's numbers as simulated, it only skips the replay line)
    resultSimulated: /simulat/i.test(document.querySelector('.result .r-left .kicker')?.textContent ?? ''),
  };
}

/** Watches the page only where a result can appear (the result and studio routes); elsewhere it reads nothing. */
function useSeen(active: boolean): Seen {
  const [seen, setSeen] = useState<Seen>(NOTHING);
  useEffect(() => {
    if (!active) { setSeen(NOTHING); return; }
    let raf = 0;
    const check = () => {
      raf = 0;
      const s = look();
      setSeen((p) => (p.resultShown === s.resultShown && p.agentsShown === s.agentsShown && p.resultSimulated === s.resultSimulated ? p : s));
    };
    const later = () => { if (!raf) raf = requestAnimationFrame(check); };
    const mo = new MutationObserver(later);
    mo.observe(document.getElementById('root') ?? document.body, { subtree: true, childList: true, attributes: true, attributeFilter: ['data-result', 'data-core'] });
    check();
    return () => { mo.disconnect(); cancelAnimationFrame(raf); };
  }, [active]);
  return seen;
}

/**
 * Glow across the app, mounted once next to <App /> in main.tsx, so no screen file changes. From the route, the store
 * and what is on the page it picks the place (places.ts) and what Glow says there:
 *
 * - Clipurile mele: three first-run tips, the first time this browser opens it; standing on the "Sonde active"
 *   panel; while Glow is hidden, a small "Arată-l pe Glow" link in its place (only here).
 * - The result (before / after): a line about the edit, then that ECHO's numbers are simulated; the bubble beside
 *   the crab in the bottom-left corner. Glow never covers the videos or the agents' report (`avoid`): where it would
 *   (phones, short windows), it stays away.
 * - Nothing on login, upload, the studio's agents, staff or any other screen.
 *
 * Drop-ins for screens that are not built yet: add a place in places.ts and one line here, e.g. on Perks (FE-07)
 * `<MascotSpot place="perks" lines={[LINES.noPerks]} />`, Crew `lines={[LINES.noCrew]}`, the empty Clipurile mele
 * (FE-03) `lines={[LINES.noClips]}`.
 */
export function MascotHost() {
  const route = useRoute();
  const signedIn = useStore((s) => s.signedIn);
  const seen = useSeen(signedIn && (route.name === 'result' || route.name === 'studio'));
  const place = placeFor({ signedIn, route: route.name, resultShown: seen.resultShown, agentsShown: seen.agentsShown });

  if (place === 'clips') {
    return <MascotSpot key="clips" place="clips" lines={SCRIPTS.clipsFirstRun} once="clips-tips" standOn=".probes-legend" offerShow />;
  }
  if (place === 'result') {
    return <MascotSpot key={`result:${route.name}:${route.param ?? ''}`} place="result" lines={resultScript(seen.resultSimulated)} beside avoid={['.pair', '.r-left']} />;
  }
  return null;
}
