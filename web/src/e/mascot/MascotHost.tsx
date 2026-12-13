import { Component, useEffect, useState, type ReactNode } from 'react';
import { LINES, type MascotLine } from '../../shared/mascot-copy';
import { useStore } from '../../shared/store';
import { useGlowLevel } from './level';
import { MascotSpot, type Layout } from './MascotSpot';
import { NOTHING_ON_SCREEN, placeFor, readPage, sameScreen, type EmptyState, type OnScreen } from './places';
import { markSaid, useMascotMemory, wasSaid } from './prefs';

/** What the fan closed (or hid Glow on): for this tab's session (an empty state's hint, the Perks hello), so it does
 *  not come back on every visit. */
function remember(lines: readonly MascotLine[]) {
  for (const l of lines) markSaid(l.id);
}
const unsaid = (lines: readonly MascotLine[]) => lines.filter((l) => !wasSaid(l.id));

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

/** On Perks, between the quests and the sky: the crab with its bubble beside it; where that would cover the panels,
 *  a smaller crab and bubble. */
const PERKS_LAYOUTS: readonly Layout[] = [{}, { size: 64, compact: true }];
const PERKS_AVOID = ['.perks-panel', '.orbit-note', '.quests-panel', '.perk-detail'];

/** What Glow says on Perks: the empty states, else hello. */
const perksLines = (empty: EmptyState | null): readonly MascotLine[] =>
  empty === 'perks' ? [LINES.noPerks] : empty === 'perks-soon' ? [LINES.perksSoon] : [LINES.perksHello];

/**
 * Glow, mounted once next to <App /> in main.tsx, so no screen file changes. From the screen App.tsx shows and what
 * is on the page it picks the place (places.ts) and what Glow says there. The crab's sea glow shines as bright as
 * the fan's glow level (FE-19).
 *
 * - Perks only (team decision, 13 Dec): hello (its light shows the glow level), or what lights the first star, or
 *   that perks come soon; in the corner between the quests and the sky, never over them, the heading or a perk's
 *   details; while Glow is hidden, a small "Arată-l pe Glow" link in its place.
 * - Nothing on login, the session check, Clipurile mele, upload, the studio, the result, Crew, staff or any other
 *   screen, nor while a dialog is open (e.g. FE-07's perks celebration, which has its own crab): it waits.
 *
 * One spot per place, with a key that stays while the fan stays (filters, loading), so the crab is never rebuilt
 * under them. A line the fan closed is not said again: the tips on this device, the others in this tab (prefs.ts).
 */
function Host() {
  const page = usePage();
  const place = placeFor(page);
  const userId = useStore((s) => s.user?.id ?? null);
  useMascotMemory();                                   // what Glow remembers is read below: render again when it changes
  const key = place;
  const glow = useGlowLevel(userId, key);

  if (place === 'perks') {
    return (
      <MascotSpot key={key} place="perks" lines={unsaid(perksLines(page.empty))} onSaid={remember} beside layouts={PERKS_LAYOUTS}
        avoid={PERKS_AVOID} offerShow glow={glow} />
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
