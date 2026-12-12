// @ts-nocheck: main has no Vitest yet (FE-01, PR #12 adds it); without it `tsc --noEmit` cannot resolve 'vitest'.
// Remove this line once Vitest is on main, so the test is type-checked too.
import { describe, expect, it } from 'vitest';
import { stripHeight } from './Mascot';
import {
  BUBBLE_MIN_PX, GAP_PX, HALF_WIDTH_PER_PX, bubbleAt, bubbleFromLeft, crabSize, fitBubble, laneWidth, overlaps, standOn,
} from './spot';
import { EDGE_PX, groundPx, WALK_ROOM_PX } from './stage';

const box = (left: number, top: number, right: number, bottom: number) => ({ left, top, right, bottom });

describe("Glow's lane", () => {
  it('is too narrow for the crab to walk in (stage.ts), but wide enough to stand in', () => {
    for (const size of [64, 80]) {
      const room = laneWidth(size) - 2 * (HALF_WIDTH_PER_PX * size + EDGE_PX);   // what stage.ts would have to walk
      expect(room).toBeLessThan(WALK_ROOM_PX);
      expect(room).toBeGreaterThan(0);
    }
  });

  it('is smaller on phones', () => {
    expect(crabSize(390)).toBe(64);
    expect(crabSize(1440)).toBe(80);
  });

  it("puts the crab's feet on the top edge of a panel, at its right end, inside the screen", () => {
    const vp = { width: 1440, height: 900 };
    const panel = box(22, 754, 540, 882);
    const at = standOn(panel, vp, 80, groundPx(80));
    const feet = vp.height - at.bottom - groundPx(80);
    expect(Math.abs(feet - panel.top)).toBeLessThanOrEqual(3);
    expect(at.left).toBeGreaterThanOrEqual(panel.left);
    expect(at.left + laneWidth(80)).toBeLessThanOrEqual(panel.right);
    expect(at.left + laneWidth(80)).toBeGreaterThan(panel.right - 12);
    expect(standOn(box(0, 700, 60, 800), vp, 80, 16).left).toBeGreaterThanOrEqual(8);
    expect(standOn(box(1300, 700, 1500, 800), vp, 80, 16).left + laneWidth(80)).toBeLessThanOrEqual(vp.width - 8);
  });

  it("leaves room in Mascot's strip for the hop above the crab", () => {
    expect(stripHeight(80) - groundPx(80)).toBeGreaterThan(80 * 1.5);
  });

  it('opens the bubble towards the middle of the screen', () => {
    expect(bubbleFromLeft(box(10, 0, 150, 10), 390)).toBe(true);
    expect(bubbleFromLeft(box(300, 0, 380, 10), 390)).toBe(false);
  });
});

describe("the bubble's place", () => {
  const lane = box(155, 700, 292, 868);                  // a crab on the left, in a 768 px window
  const middle = (lane.left + lane.right) / 2;
  const clips = box(432, 80, 746, 1004);                 // the clip grid on the right

  it('stays inside the screen, its tail over the crab', () => {
    for (const [l, vw] of [[lane, 768], [box(39, 600, 154, 738), 320]] as const) {
      const b = bubbleAt(l, vw, { beside: false, fromLeft: true, max: 300 });
      expect(l.left + b.x).toBeGreaterThanOrEqual(GAP_PX);
      expect(l.left + b.x + b.width).toBeLessThanOrEqual(vw - GAP_PX);
    }
  });

  it('above the crab: slides and narrows to end before the clips, still over the crab', () => {
    const b = fitBubble(lane, [clips], 768, { beside: false, fromLeft: true, max: 300 })!;
    const left = lane.left + b.x;
    expect(left + b.width).toBeLessThanOrEqual(clips.left - GAP_PX);
    expect(left).toBeGreaterThanOrEqual(GAP_PX);
    expect(left).toBeLessThan(middle);
    expect(left + b.width).toBeGreaterThan(middle);
    expect(b.width).toBe(300);                           // there was room once slid
  });

  it('beside the crab: narrows to the gap before the videos, or gives up under the minimum', () => {
    const corner = box(16, 662, 131, 800);
    const videos = box(357, 192, 923, 692);
    const b = fitBubble(corner, [videos], 1280, { beside: true, fromLeft: true, max: 248 })!;
    expect(corner.left + b.x).toBe(corner.right - 8);    // its tail still at the crab
    expect(corner.left + b.x + b.width).toBeLessThanOrEqual(videos.left - GAP_PX);
    expect(b.width).toBeGreaterThanOrEqual(BUBBLE_MIN_PX);
    expect(fitBubble(corner, [box(280, 192, 900, 692)], 1024, { beside: true, fromLeft: true, max: 248 })).toBe(null);
  });

  it('gives up when what it hits is on the crab\'s side (above it), where narrower cannot help', () => {
    expect(fitBubble(lane, [box(0, 400, 400, 600)], 768, { beside: false, fromLeft: true, max: 300 })).toBe(null);
  });
});

describe('overlaps', () => {
  const b = box(0, 0, 100, 100);
  it('is true only when two boxes share some area', () => {
    expect(overlaps(b, box(50, 50, 150, 150))).toBe(true);
    expect(overlaps(b, box(100, 0, 200, 100))).toBe(false);   // touching
    expect(overlaps(b, box(0, 120, 100, 200))).toBe(false);
    expect(overlaps(b, box(10, 10, 10, 90))).toBe(false);     // empty
  });
});
