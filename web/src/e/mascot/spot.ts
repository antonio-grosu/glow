/**
 * Where Glow stands on a screen and where its bubble goes: plain geometry for MascotSpot, so it is easy to test.
 *
 * A speaking crab must stay next to its bubble, but stage.ts keeps the crab's position to itself and walks it
 * anywhere along its strip. So MascotSpot gives the crab a strip (a "lane") only a little wider than the crab:
 * with less than WALK_ROOM_PX to walk, stage.ts stands it still by itself ("no room to walk").
 */
import { EDGE_PX, WALK_ROOM_PX } from './stage';

export interface Box { left: number; top: number; right: number; bottom: number }

/** Half the crab's width for each px of its height (measured in Chrome: 56.6 px at 80 px; stage.ts reads it from the model). */
export const HALF_WIDTH_PER_PX = 56.6 / 80;

/** The lane: the crab, stage.ts's margin on both sides, and half the room the crab would need to walk. */
export const laneWidth = (size: number) => Math.round(2 * (HALF_WIDTH_PER_PX * size + EDGE_PX) + WALK_ROOM_PX / 2);

/** The crab's size for a screen width: smaller on phones. */
export const crabSize = (viewportWidth: number) => (viewportWidth <= 600 ? 64 : 80);

/** The bubble's width: at most BUBBLE_ABOVE_PX above the crab, BUBBLE_BESIDE_PX beside it; never under BUBBLE_MIN_PX. */
export const BUBBLE_ABOVE_PX = 300;
export const BUBBLE_BESIDE_PX = 248;
export const BUBBLE_MIN_PX = 176;
/** The gap the bubble keeps from what it must not cover, and from the screen's edges. */
export const GAP_PX = 12;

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

/** The bubble's place: its left edge from the lane's left edge, and its width (px). */
export interface BubblePlace { x: number; width: number }

export interface BubbleOptions {
  /** beside the crab (towards the middle of the screen) rather than above it */
  beside: boolean;
  fromLeft: boolean;
  /** the widest the bubble may be */
  max: number;
}

/** Where the bubble goes when nothing is in the way: above the crab from the lane's edge, or beside it. */
export function bubbleAt(lane: Box, viewportWidth: number, o: BubbleOptions): BubblePlace {
  const laneW = lane.right - lane.left;
  if (o.beside) {
    const width = Math.min(o.max, o.fromLeft ? viewportWidth - lane.right + 8 - GAP_PX : lane.left + 8 - GAP_PX);
    return { x: o.fromLeft ? laneW - 8 : 8 - width, width };
  }
  // above: from the lane's edge, slid back inside the screen on a narrow one
  const width = Math.min(o.max, viewportWidth - 2 * GAP_PX);
  const start = o.fromLeft
    ? Math.max(GAP_PX, Math.min(lane.left, viewportWidth - GAP_PX - width))
    : Math.min(viewportWidth - GAP_PX, Math.max(lane.right, GAP_PX + width)) - width;
  return { x: start - lane.left, width };
}

/**
 * The bubble made narrower (down to BUBBLE_MIN_PX), and above the crab also slid towards the screen's edge, so it ends
 * GAP_PX before the boxes it `hit` on the side it opens to. Null when that leaves too little room, when something it
 * hit is on the crab's side (narrower would not help), or when the tail could no longer point at the crab.
 */
export function fitBubble(lane: Box, hit: readonly Box[], viewportWidth: number, o: BubbleOptions): BubblePlace | null {
  const middle = (lane.left + lane.right) / 2;
  if (o.fromLeft) {
    if (hit.some((h) => h.left <= middle)) return null;
    const end = Math.min(...hit.map((h) => h.left)) - GAP_PX;                 // the bubble's right edge at most
    if (o.beside) {
      const start = lane.right - 8;
      const width = Math.min(o.max, end - start);
      return width >= BUBBLE_MIN_PX ? { x: start - lane.left, width } : null;
    }
    const width = Math.min(o.max, end - GAP_PX);
    const start = Math.max(GAP_PX, Math.min(lane.left, end - width));
    if (width < BUBBLE_MIN_PX || start > middle - 20 || start + width < middle + 20) return null;
    return { x: start - lane.left, width };
  }
  if (hit.some((h) => h.right >= middle)) return null;
  const end = Math.max(...hit.map((h) => h.right)) + GAP_PX;                  // the bubble's left edge at least
  if (o.beside) {
    const start = lane.left + 8;                                               // its right edge
    const width = Math.min(o.max, start - end);
    return width >= BUBBLE_MIN_PX ? { x: 8 - width, width } : null;
  }
  const width = Math.min(o.max, viewportWidth - GAP_PX - end);
  const right = Math.min(viewportWidth - GAP_PX, Math.max(lane.right, end + width));
  const start = right - width;
  if (width < BUBBLE_MIN_PX || start > middle - 20 || right < middle + 20) return null;
  return { x: start - lane.left, width };
}
