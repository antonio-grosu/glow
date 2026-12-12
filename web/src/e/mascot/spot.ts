/**
 * Where Glow stands on a screen: plain geometry for MascotSpot, without React or three.js, so it is easy to test.
 *
 * A speaking crab must stay next to its bubble, but stage.ts keeps the crab's position to itself and walks it
 * anywhere along its strip. So MascotSpot gives the crab a strip (a "lane") only a little wider than the crab:
 * with less than 24 px to walk, stage.ts stands it still by itself ("no room to walk"), and the bubble sits above.
 */

export interface Box { left: number; top: number; right: number; bottom: number }

/** The crab is about 1.42 times as wide as it is tall (measured: half-width 56.6 px at 80 px). Its lane adds the
 *  6 px stage.ts keeps on each side plus 12 px: under the 24 px stage.ts needs before it walks. */
export const laneWidth = (size: number) => Math.round(size * 1.42 + 24);

/** The height of Mascot's strip (Mascot.tsx): room for the hop and the sparkles above the crab. */
export const stripHeight = (size: number, ground: number) => Math.round(size * 1.75 + ground + 12);

/** The crab's size for a screen width: smaller on phones. */
export const crabSize = (viewportWidth: number) => (viewportWidth <= 600 ? 64 : 80);

/** True when two boxes share some area (touching edges do not count; empty boxes never overlap). */
export function overlaps(a: Box, b: Box): boolean {
  if (a.right <= a.left || a.bottom <= a.top || b.right <= b.left || b.bottom <= b.top) return false;
  return a.left < b.right && b.left < a.right && a.top < b.bottom && b.top < a.bottom;
}

/**
 * The lane's place (CSS `left` and `bottom`, in px) so the crab stands on the top edge of `anchor` (e.g. a HUD panel),
 * at its right end, kept 8 px inside the screen. `ground` is how far above the lane's bottom the crab's feet are.
 */
export function standOn(anchor: Box, viewport: { width: number; height: number }, size: number, ground: number) {
  const w = laneWidth(size);
  const left = Math.min(Math.max(8, anchor.right - w - 6), viewport.width - w - 8);
  const bottom = Math.max(0, viewport.height - anchor.top - ground + 3);
  return { left: Math.round(left), bottom: Math.round(bottom) };
}

/** The bubble opens towards the middle of the screen: from the lane's left edge when the crab is in the left half. */
export const bubbleFromLeft = (lane: Box, viewportWidth: number) => (lane.left + lane.right) / 2 <= viewportWidth / 2;
