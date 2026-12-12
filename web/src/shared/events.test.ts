import { describe, expect, it } from 'vitest';
import { checkDraft, checkReferenceFile, draftOf, emptyDraft, formatClock, isInProgress, MAX_REFERENCE_BYTES, parseClock, referenceState, STATE_LABEL, type EventDraft, type FestivalEvent, type Reference } from './events';

const event = (status: Reference['status'] | null): FestivalEvent => ({
  id: 'ev_1', festival: 'beachplease', stage: 'Main Stage', night: 'Noaptea 4', starts_at: '2027-07-10T18:00:00.000Z', ends_at: '2027-07-11T00:00:00.000Z',
  sets: [{ artist: 'Yeat', song: null, ref_start_s: 3734, ref_end_s: 7200 }],
  reference: status && { id: 'r', kind: 'video', duration_s: null, recording_started_at: '2027-07-10T18:00:00Z', status, error: null, processing_s: null, covers: null },
});

const draft = (patch: Partial<EventDraft> = {}): EventDraft => ({
  festival: 'beachplease', stage: 'Main Stage', night: 'Noaptea 4', startsAt: '2027-07-10T21:00', endsAt: '2027-07-11T03:00', sets: [], ...patch,
});

describe('reference status', () => {
  it.each([
    [null, 'fără înregistrare', false],
    ['uploading', 'se încarcă', true],
    ['processing', 'se procesează', true],
    ['ready', 'gata', false],
    ['failed', 'eroare', false],
  ] as const)('%s → "%s"', (status, label, inProgress) => {
    expect(STATE_LABEL[referenceState(event(status))]).toBe(label);
    expect(isInProgress(event(status))).toBe(inProgress);
  });
});

describe('checkDraft', () => {
  it('turns Bucharest times into UTC and trims the text', () => {
    const result = checkDraft(draft({ stage: '  Main Stage ', sets: [{ artist: ' Yeat ', song: '', from: '1:02:14', to: '2:00:00' }] }));
    expect(result).toEqual({ input: {
      festival: 'beachplease', stage: 'Main Stage', night: 'Noaptea 4', starts_at: '2027-07-10T18:00:00.000Z', ends_at: '2027-07-11T00:00:00.000Z',
      sets: [{ artist: 'Yeat', song: null, ref_start_s: 3734, ref_end_s: 7200 }],
    } });
  });

  it('asks for every required field', () => {
    expect(checkDraft(emptyDraft('galaxia'))).toEqual({ errors: {
      stage: 'Scrie scena.', night: 'Scrie noaptea, de exemplu „Noaptea 4”.', startsAt: 'Alege data și ora de început.', endsAt: 'Alege data și ora de sfârșit.',
    } });
  });

  it('refuses an end before the start', () => {
    expect(checkDraft(draft({ endsAt: '2027-07-10T20:00' }))).toEqual({ errors: { endsAt: 'Evenimentul trebuie să se termine după ce începe.' } });
  });

  it('checks every set', () => {
    const sets = [{ artist: '', song: '', from: '1:70', to: '' }, { artist: 'Yeat', song: 'Talk', from: '1:00:00', to: '0:59:00' }];
    expect(checkDraft(draft({ sets }))).toEqual({ errors: {
      'sets.0.artist': 'Scrie artistul.', 'sets.0.from': 'Ora din înregistrare, de exemplu 1:02:14.', 'sets.0.to': 'Ora din înregistrare, de exemplu 1:58:00.',
      'sets.1.to': 'Setul trebuie să se termine după ce începe.',
    } });
  });

  it('gives back the event it was made from', () => {
    const original = event('ready');
    const result = checkDraft(draftOf(original));
    expect(result).toEqual({ input: { festival: original.festival, stage: original.stage, night: original.night, starts_at: original.starts_at, ends_at: original.ends_at, sets: original.sets } });
  });
});

describe('clock text', () => {
  it.each([['1:02:14', 3734], ['62:14', 3734], ['45', 45], [' 0:30 ', 30]])('parses %s', (text, seconds) => expect(parseClock(text)).toBe(seconds));
  it.each(['', '1:60', '1:02:60', 'a:10', '1:2:3:4', '-5'])('refuses "%s"', (text) => expect(parseClock(text)).toBeNull());
  it.each([[3734, '1:02:14'], [125, '2:05'], [0, '0:00']])('formats %s', (seconds, text) => expect(formatClock(seconds)).toBe(text));
});

describe('checkReferenceFile', () => {
  it.each(['set.MP4', 'set.mov', 'set.m4v', 'set.wav', 'set.m4a', 'set.mp3'])('accepts %s', (name) => expect(checkReferenceFile({ name, size: 10 })).toBeNull());
  it('refuses other types, empty files and files over 10 GB', () => {
    expect(checkReferenceFile({ name: 'set.avi', size: 10 })).toBe('Alege un video (.mp4, .mov, .m4v) sau un audio (.wav, .m4a, .mp3).');
    expect(checkReferenceFile({ name: 'set.mp4', size: 0 })).toBe('Fișierul e gol.');
    expect(checkReferenceFile({ name: 'set.mp4', size: MAX_REFERENCE_BYTES + 1 })).toBe('Fișierul are peste 10 GB.');
    expect(checkReferenceFile({ name: 'set.mp4', size: MAX_REFERENCE_BYTES })).toBeNull();
  });
});
