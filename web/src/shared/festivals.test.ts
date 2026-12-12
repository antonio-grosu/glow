import { afterEach, describe, expect, it, vi } from 'vitest';
import { startRun } from './backend';
import { acceptsUploads, checkClipFile, checkRecordedAt, fanTime, fileTime, MAX_CLIP_BYTES, noReferenceFor, readyEventAt, type FestivalEventSummary, type FestivalOption } from './festivals';
import { uploadFile } from './upload';

vi.mock('./upload', () => ({ uploadFile: vi.fn().mockResolvedValue({ id: 'run_1', event: null, recorded_at: null, recorded_at_source: null }) }));
afterEach(() => vi.clearAllMocks());

const event = (reference: FestivalEventSummary['reference'], starts: string, ends: string): FestivalEventSummary => ({ id: 'ev', name: 'BP · Main Stage · Noaptea 4', stage: 'Main Stage', night: 'Noaptea 4', starts_at: starts, ends_at: ends, reference });
const festival = (events: FestivalEventSummary[] | null): FestivalOption => ({ id: 'beachplease', name: 'Beach, Please!', family: 'Beach, Please!', events });

describe('checkClipFile', () => {
  it.each(['clip.mp4', 'IMG_0001.MOV', 'clip.m4v'])('accepts %s', (name) => expect(checkClipFile({ name, size: 10 })).toBeNull());
  it('refuses other types, empty files and clips over 1 GB', () => {
    expect(checkClipFile({ name: 'clip.avi', size: 10 })).toBe('GLOW ia .mp4, .mov, .m4v.');
    expect(checkClipFile({ name: 'clip.mp4', size: 0 })).toBe('Fișierul e gol.');
    expect(checkClipFile({ name: 'clip.mp4', size: MAX_CLIP_BYTES + 1 })).toBe('Clipul e mai mare de 1 GB.');
    expect(checkClipFile({ name: 'clip.mp4', size: MAX_CLIP_BYTES })).toBeNull();
  });
});

describe('checkRecordedAt', () => {
  const now = Date.parse('2026-12-12T12:00:00Z');
  it('is optional', () => expect(checkRecordedAt('', now)).toEqual({ iso: null }));
  it('turns Romanian time into UTC', () => expect(checkRecordedAt('2026-07-11T00:41', now)).toEqual({ iso: '2026-07-10T21:41:00.000Z' }));
  it.each([
    ['2027-07-10T22:00', 'Ora nu poate fi în viitor.'],
    ['2019-12-31T23:59', 'Ora trebuie să fie după 1 ianuarie 2020.'],
    ['2026-02-30T10:00', 'Alege data și ora la care ai filmat.'],
  ])('refuses %s', (local, error) => expect(checkRecordedAt(local, now)).toEqual({ error }));
});

describe('festivals and events', () => {
  const ready = event('ready', '2026-07-10T18:00:00Z', '2026-07-11T00:00:00Z');
  it('accepts uploads only with a ready reference, or when the server could not be asked', () => {
    expect(acceptsUploads(festival([ready]))).toBe(true);
    expect(acceptsUploads(festival([event('processing', ready.starts_at, ready.ends_at)]))).toBe(false);
    expect(acceptsUploads(festival([]))).toBe(false);
    expect(acceptsUploads(festival(null))).toBe(true);
  });
  it.each([
    ['2026-07-10T17:00:00Z', true], ['2026-07-10T16:59:00Z', false], ['2026-07-11T01:00:00Z', true], ['2026-07-11T01:01:00Z', false],
  ])('a time of %s matches the event: %s (one hour of margin)', (iso, matches) => {
    expect(readyEventAt(festival([ready]), iso)).toBe(matches ? ready : null);
  });
  it('never matches an event whose reference is not ready', () => {
    expect(readyEventAt(festival([event('processing', ready.starts_at, ready.ends_at)]), '2026-07-10T20:00:00Z')).toBeNull();
  });
  it('reads the file time in Romanian time', () => expect(fileTime({ lastModified: Date.parse('2026-07-10T21:41:30Z') })).toBe('2026-07-11T00:41'));
});

describe('startRun', () => {
  const file = new File(['x'], 'IMG 0001.mov', { type: 'video/quicktime' });
  it('sends the name, the festival and the time', async () => {
    await startRun({ file, festival: 'galaxia', recordedAt: '2026-07-10T21:41:00.000Z' }, vi.fn());
    expect(vi.mocked(uploadFile).mock.calls[0][0]).toBe('/api/runs?name=IMG+0001.mov&festival=galaxia&recorded_at=2026-07-10T21%3A41%3A00.000Z');
    expect(vi.mocked(uploadFile).mock.calls[0][1]).toBe(file);
  });
  it('leaves the time out when there is none', async () => {
    await startRun({ file, festival: 'beachplease', recordedAt: null }, vi.fn());
    expect(vi.mocked(uploadFile).mock.calls[0][0]).toBe('/api/runs?name=IMG+0001.mov&festival=beachplease');
  });
});

describe('a time from the file is only a hint', () => {
  const ready = event('ready', '2026-07-10T18:00:00Z', '2026-07-11T00:00:00Z');
  const picked = '2026-07-11T11:10:00.000Z';
  it('is not sent and does not block, even when it matches no event', () => {
    expect(fanTime(picked, true)).toBeNull();
    expect(noReferenceFor(festival([ready]), fanTime(picked, true))).toBe(false);
  });
  it('the fan\'s own time still blocks outside every event, and passes inside one', () => {
    expect(noReferenceFor(festival([ready]), fanTime(picked, false))).toBe(true);
    expect(noReferenceFor(festival([ready]), fanTime('2026-07-10T21:41:00.000Z', false))).toBe(false);
  });
  it('without a ready reference nothing goes up, whatever the time', () => {
    expect(noReferenceFor(festival([event('processing', ready.starts_at, ready.ends_at)]), null)).toBe(true);
  });
});
