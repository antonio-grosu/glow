import { describe, expect, it } from 'vitest';
import type { Edl, EdlSegment } from './media';
import { anglesOf, buildRun, replayLimit } from './pipeline';

const segment = (source: string, at_s: number, length: number): EdlSegment => ({
  source, in_s: 0, out_s: length, at_s, master_in: 0, speed: 1, reason: 'test', audio: {},
});
const crewEdl: Edl = {
  output: { width: 1080, height: 1920, fps: 30 },
  segments: [
    segment('fan:02_gc_b.mp4', 0, 1.2),
    segment('fan:01_gc_a.mp4', 1.2, 1.5),
    segment('fan:01_gc_a.mp4', 2.7, 0.5),
    segment('fan:02_gc_b.mp4', 3.2, 1.5),
  ],
  overlays: [],
  metrics: { fan_pov_ratio: 1, duration_s: 4.7, cuts: 2 },
};

describe('the agent that picks the shots', () => {
  it('is CREW for a crew edit and POW for a fan clip', () => {
    expect(buildRun({}, 'crew').cutter).toBe('crew');
    expect(buildRun({}).cutter).toBe('pow');
  });
});

describe('a crew edit in the studio', () => {
  it('sends the angles through SYNC → SENT → CREW → HOOK, with CREW in POW\'s place', () => {
    const script = buildRun({ edl: crewEdl }, 'crew');
    expect(script.events.some((e) => e.text === 'Trimit unghiurile la agenți: SYNC → SENT → CREW → HOOK')).toBe(true);
    expect(script.events.some((e) => e.agent === 'pow')).toBe(false);
    const crewEvents = script.events.filter((e) => e.agent === 'crew');
    expect(crewEvents.every((e) => e.at >= script.windows.pow[0] && e.at <= script.windows.pow[1])).toBe(true);
  });

  it('names each angle in the order it first appears, and lights every shot', () => {
    expect(anglesOf(crewEdl)).toEqual(['fan:02_gc_b.mp4', 'fan:01_gc_a.mp4']);
    const shots = buildRun({ edl: crewEdl }, 'crew').events.filter((e) => e.agent === 'crew' && e.data?.seg !== undefined);
    expect(shots.map((e) => e.text)).toEqual(['0:00.0 → Unghiul 1', '0:01.2 → Unghiul 2', '', '0:03.2 → Unghiul 1']);
  });

  it("reports CREW's cuts and angles, and no POW result", () => {
    const { results, events } = buildRun({ edl: crewEdl }, 'crew');
    expect(results.crew).toEqual({ cuts: 2, angles: ['fan:02_gc_b.mp4', 'fan:01_gc_a.mp4'] });
    expect(results.pow).toBeUndefined();
    expect(events.find((e) => e.agent === 'crew' && e.kind === 'result')?.text).toBe('2 tăieturi pe beat · 2 unghiuri');
  });

  it('shows SYNC and SENT as done before their answers can be read', () => {
    const { results, events } = buildRun({ sync: null, sent: null }, 'crew');
    expect(results.sync).toBeNull();
    expect(results.sent).toBeNull();
    expect(events.find((e) => e.agent === 'sync' && e.kind === 'result')?.text).toBe('Unghiurile voastre, pe ceasul concertului');
    expect(events.find((e) => e.agent === 'sent' && e.kind === 'result')?.text).toBe('Emoția fiecărui unghi · nimic adăugat');
  });

  it('plays past SYNC and SENT once they ran, even before their answers are read', () => {
    expect(replayLimit({}, false)).toBeLessThan(replayLimit({ sync: null }, false));
    expect(replayLimit({ sync: null }, false)).toBeLessThan(replayLimit({ sync: null, sent: null }, false));
    expect(replayLimit({ sync: null, sent: null, edl: crewEdl, hook: null }, true)).toBe(Infinity);
  });
});

describe('a fan clip in the studio', () => {
  it('keeps POW and its result', () => {
    const { results, events } = buildRun({ edl: { ...crewEdl, metrics: { fan_pov_ratio: 0.86, duration_s: 4.7, cuts: 3 } } });
    expect(results.pow).toEqual({ cuts: 3, fanPov: 0.86, officials: [] });
    expect(results.crew).toBeUndefined();
    expect(events.some((e) => e.agent === 'crew')).toBe(false);
  });
});


describe('a CHOIR clip in the studio', () => {
  it('uses CHOIR between SENT and HOOK and names each phone', () => {
    const script = buildRun({ sync: null, sent: null, edl: crewEdl, hook: null }, 'choir');
    expect(script.cutter).toBe('choir');
    expect(script.hasPlan).toBe(false);
    expect(replayLimit({ sync: null, sent: null, edl: crewEdl, hook: null }, true)).toBe(Infinity);
    expect(script.events.some((event) => event.agent === 'pow' || event.agent === 'crew')).toBe(false);
    expect(script.events.find((event) => event.agent === 'choir' && event.kind === 'result')?.text).toBe('2 tăieturi pe beat · 2 telefoane');
    expect(script.results.choir?.phones).toHaveLength(2);
    expect(script.results.crew).toBeUndefined();
    expect(script.events.filter((event) => event.agent === 'choir' && event.data?.seg !== undefined).map((event) => event.text)).toEqual(['0:00.0 → Telefonul 1', '0:01.2 → Telefonul 2', '', '0:03.2 → Telefonul 1']);
  });
});


it('keeps the planning window and replay hold when a choir run includes a plan', () => {
  const input = { sync: null, sent: null, hook: null, plan: null };
  const script = buildRun(input, 'choir');
  expect(script.hasPlan).toBe(true);
  expect(script.windows.plan[0]).toBe(script.windows.hook[1]);
  expect(script.windows.render[0]).toBe(script.windows.plan[1]);
  expect(replayLimit(input, false)).toBeGreaterThan(script.windows.plan[0]);
  expect(replayLimit(input, false)).toBeLessThan(script.windows.plan[1]);
});
