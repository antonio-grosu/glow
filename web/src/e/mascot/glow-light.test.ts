import { describe, expect, it } from 'vitest';
import { LEVELS } from '../../shared/glow';
import { DESIGNED_GLOW, GLOW_LIGHT, glowLight } from './stage';

describe('the sea glow follows the glow level', () => {
  it('has one brightness per FE-19 level', () => {
    expect(GLOW_LIGHT).toHaveLength(LEVELS.length);
  });

  it('shines at level 1 exactly as the crab was designed, so a Mascot without `glow` looks as before', () => {
    expect(DESIGNED_GLOW).toBe(1);
    expect(glowLight(DESIGNED_GLOW)).toEqual({ dim: 1, white: 0, puddle: 1 });
  });

  it('gets brighter with every level and never dimmer', () => {
    for (let level = 1; level < GLOW_LIGHT.length; level++) {
      const below = glowLight(level - 1), here = glowLight(level);
      expect(here.dim).toBeGreaterThanOrEqual(below.dim);
      expect(here.white).toBeGreaterThanOrEqual(below.white);
      expect(here.puddle).toBeGreaterThan(below.puddle);
    }
    expect(glowLight(0).dim).toBeLessThan(1);
    expect(glowLight(3).white).toBeGreaterThan(0);
  });

  it('clamps the level to 0..3', () => {
    expect(glowLight(-2)).toBe(GLOW_LIGHT[0]);
    expect(glowLight(7)).toBe(GLOW_LIGHT[3]);
    expect(glowLight(1.4)).toBe(GLOW_LIGHT[1]);
    expect(glowLight(Number.NaN)).toBe(GLOW_LIGHT[0]);
  });
});
