import { cleanup, render } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';

// the three.js stage is replaced by one that records the levels it is given
const levels: number[] = [];
vi.mock('./stage', async (importOriginal) => ({
  ...(await importOriginal<typeof import('./stage')>()),
  MascotStage: class {
    setGlow(level: number) { levels.push(level); }
    setMood() {}
    setSize() {}
    dispose() {}
  },
}));
const { Mascot } = await import('./Mascot');
const { DESIGNED_GLOW } = await import('./stage');

afterEach(() => { cleanup(); levels.length = 0; });

describe("Mascot's glow prop", () => {
  it('gives the stage the level, and the designed one when the prop is left out again', () => {
    const { rerender } = render(<Mascot glow={3} />);
    expect(levels.at(-1)).toBe(3);
    rerender(<Mascot glow={0} />);
    expect(levels.at(-1)).toBe(0);
    rerender(<Mascot />);
    expect(levels.at(-1)).toBe(DESIGNED_GLOW);
  });

  it('without the prop, shows the crab as designed', () => {
    render(<Mascot mood="celebrate" />);
    expect(levels.every((l) => l === DESIGNED_GLOW)).toBe(true);
  });
});
