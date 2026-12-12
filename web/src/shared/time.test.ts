import { describe, expect, it } from 'vitest';
import { bucharestToIso, isoToBucharest } from './time';

describe('Bucharest wall-clock time', () => {
  it.each([
    ['2027-07-10T22:00', '2027-07-10T19:00:00.000Z'],
    ['2027-01-10T22:00', '2027-01-10T20:00:00.000Z'],
    ['2027-03-28T04:00', '2027-03-28T01:00:00.000Z'],
    ['2027-10-31T02:30', '2027-10-30T23:30:00.000Z'],
  ])('%s in Bucharest is %s', (local, iso) => {
    expect(bucharestToIso(local)).toBe(iso);
    expect(isoToBucharest(iso)).toBe(local);
  });

  it.each(['', '2027-07-10', '2027-02-31T10:00', '2027-07-10T24:00', '2027-03-28T03:30'])('refuses "%s"', (local) => {
    expect(bucharestToIso(local)).toBeNull();
  });
});
