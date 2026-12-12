// @ts-nocheck: main has no Vitest yet (FE-01, PR #12 adds it); without it `tsc --noEmit` cannot resolve 'vitest'.
// Remove this line once Vitest is on main, so the test is type-checked too.
import { describe, expect, it } from 'vitest';
import { clipsScript, crabMood, EVENT_MOOD, LINES, lineProblems, MAX_LINE_CHARS, moodFor, moodWhileSpeaking, resultScript, type CardMood, type MascotEvent } from './mascot-copy';

const ALL = Object.values(LINES);

describe('every line Glow says', () => {
  it('is at most 80 characters, with comma-below ș/ț, and labelled "simulat" exactly when it talks about simulated numbers', () => {
    expect(MAX_LINE_CHARS).toBe(80);
    expect(ALL.flatMap(lineProblems)).toEqual([]);
    for (const l of ALL) expect([...l.text].length).toBeLessThanOrEqual(80);
  });

  it('never says linking a post brings real numbers (stats stay simulated until TikTok is connected)', () => {
    expect(LINES.linkPost.simulated).toBe(true);
    expect(LINES.linkPost.text).toMatch(/TikTok/);
  });

  it('has a unique id', () => {
    expect(new Set(ALL.map((l) => l.id)).size).toBe(ALL.length);
  });

  it('catches a line that breaks the rules', () => {
    expect(lineProblems({ id: 'x', event: 'around', text: 'a'.repeat(81) })).toHaveLength(1);
    expect(lineProblems({ id: 'x', event: 'around', text: 'Cifrele sunt simulate.' })).toHaveLength(1);
    expect(lineProblems({ id: 'x', event: 'around', text: 'Ăsta e un clip.', simulated: true })).toHaveLength(1);
    expect(lineProblems({ id: 'x', event: 'edit-ready', text: 'Ai 1M vizualizări simulate!', simulated: true })).toHaveLength(1);   // celebrates them
    expect(lineProblems({ id: 'x', event: 'around', text: 'Uite ce faţă' })).toHaveLength(1);
  });
});

describe('which app event gives which mood', () => {
  it('maps the card moods onto the crab: happy and celebrating hop, thinking, sleepy and pointing stand, the rest walk', () => {
    const want: Record<CardMood, string> = { happy: 'celebrate', celebrating: 'celebrate', thinking: 'idle', sleepy: 'idle', pointing: 'idle', idle: 'walk', simulat: 'walk' };
    for (const [mood, crab] of Object.entries(want)) expect(crabMood(mood as CardMood)).toBe(crab);
  });

  it('gives every app event its mood', () => {
    const want: Record<MascotEvent, string> = {
      'edit-ready': 'celebrate', 'perk-unlocked': 'celebrate',
      'first-run-tip': 'idle', 'edit-running': 'idle', 'nothing-yet': 'idle', 'link-post': 'idle',
      'around': 'walk', 'perks-soon': 'walk', 'numbers-simulated': 'walk',
    };
    expect(Object.keys(want).sort()).toEqual(Object.keys(EVENT_MOOD).sort());
    for (const [event, crab] of Object.entries(want)) expect(moodFor(event as MascotEvent)).toBe(crab);
  });

  it('never walks away while a line shows, but may still hop', () => {
    expect(moodWhileSpeaking('walk')).toBe('idle');
    expect(moodWhileSpeaking('idle')).toBe('idle');
    expect(moodWhileSpeaking('celebrate')).toBe('celebrate');
  });
});

describe('what Glow says in each place', () => {
  it('gives three first-run tips on Clipurile mele, the last one about the numbers there, with the "simulat" sign', () => {
    for (const simulated of [true, false]) {
      const tips = clipsScript(simulated);
      expect(tips).toHaveLength(3);
      expect(tips.map((l) => moodFor(l.event))).toEqual(['idle', 'idle', simulated ? 'walk' : 'idle']);
      expect(tips[2].simulated).toBe(true);
    }
    expect(clipsScript(true)[2].id).toBe('tip-views-simulated');   // the screen's numbers are labelled "simulat"
    expect(clipsScript(false)[2].id).toBe('link-post');             // they are real: how to get them, honestly
  });

  it('celebrates a real edit, says so when the run was simulated, and always labels the ECHO estimate', () => {
    expect(resultScript(false).map((l) => l.id)).toEqual(['edit-ready', 'echo-simulated']);
    expect(moodFor(resultScript(false)[0].event)).toBe('celebrate');
    expect(resultScript(true).map((l) => l.id)).toEqual(['run-simulated', 'echo-simulated']);
    for (const l of [...resultScript(true), resultScript(false)[1]]) expect(l.simulated).toBe(true);
  });
});
