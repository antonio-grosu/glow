// @ts-nocheck: main has no Vitest yet (FE-01, PR #12 adds it); without it `tsc --noEmit` cannot resolve 'vitest'.
// Remove this line once Vitest is on main, so the test is type-checked too.
import { describe, expect, it } from 'vitest';
import { bubbleFromLeft, crabSize, laneWidth, overlaps, standOn, stripHeight } from './spot';

describe("Glow's lane", () => {
  it('is too narrow for the crab to walk (stage.ts walks only with 24 px of room), but wide enough to stand in', () => {
    for (const size of [64, 80]) {
      const half = (56.6 / 80) * size;          // measured in Chrome: half-width 56.6 px at 80 px
      const room = laneWidth(size) - 2 * (half + 6);
      expect(room).toBeLessThan(24);
      expect(room).toBeGreaterThan(0);
    }
  });

  it("matches Mascot's strip and is smaller on phones", () => {
    expect(stripHeight(80, 16)).toBe(168);
    expect(crabSize(390)).toBe(64);
    expect(crabSize(1440)).toBe(80);
  });

  it('stands on the right end of a panel, inside the screen', () => {
    const vp = { width: 1440, height: 900 };
    expect(standOn({ left: 22, top: 754, right: 540, bottom: 882 }, vp, 80, 16)).toEqual({ left: 540 - laneWidth(80) - 6, bottom: 900 - 754 - 16 + 3 });
    expect(standOn({ left: 0, top: 700, right: 60, bottom: 800 }, vp, 80, 16).left).toBe(8);
    expect(standOn({ left: 1300, top: 700, right: 1500, bottom: 800 }, vp, 80, 16).left).toBe(1440 - laneWidth(80) - 8);
  });

  it('opens the bubble towards the middle of the screen', () => {
    expect(bubbleFromLeft({ left: 10, top: 0, right: 150, bottom: 10 }, 390)).toBe(true);
    expect(bubbleFromLeft({ left: 300, top: 0, right: 380, bottom: 10 }, 390)).toBe(false);
  });
});

describe('overlaps', () => {
  const box = { left: 0, top: 0, right: 100, bottom: 100 };
  it('is true only when two boxes share some area', () => {
    expect(overlaps(box, { left: 50, top: 50, right: 150, bottom: 150 })).toBe(true);
    expect(overlaps(box, { left: 100, top: 0, right: 200, bottom: 100 })).toBe(false);   // touching
    expect(overlaps(box, { left: 0, top: 120, right: 100, bottom: 200 })).toBe(false);
    expect(overlaps(box, { left: 10, top: 10, right: 10, bottom: 90 })).toBe(false);     // empty
  });
});
