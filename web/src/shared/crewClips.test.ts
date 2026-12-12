import { describe, expect, it } from 'vitest';
import { concertTime, isSyncing, overlapText, STATUS_LABEL, timelineLayout, whyNotText, type CrewClip, type CrewTimeline } from './crewClips';

const clip = (id: string, status: CrewClip['status'], start: number | null = null, end: number | null = null): CrewClip => ({
  id, user: { user_id: `u_${id}`, display_name: id }, original_name: `${id}.mp4`, duration_s: null, status, sync: null,
  master_start_s: start, master_end_s: end, poster_url: null, video_url: `/v/${id}`, added_at: '2027-07-10T21:00:00Z', mine: false,
});
const timeline = (clips: CrewClip[], overlaps: CrewTimeline['overlaps'] = []): CrewTimeline => ({ clips, overlaps, can_combine: false, why_not: null, edits: [] });

describe('timelineLayout', () => {
  it('places the placed videos on one axis from the first start to the last end, earliest first', () => {
    const layout = timelineLayout(timeline([clip('b', 'placed', 12, 22.4), clip('a', 'placed', 1, 25), clip('c', 'syncing')], [{ start_s: 12, end_s: 22.4, clip_ids: ['a', 'b'] }]))!;
    expect([layout.start_s, layout.end_s]).toEqual([1, 25]);
    expect(layout.bars.map((b) => b.clip.id)).toEqual(['a', 'b']);
    expect([layout.bars[0].left, layout.bars[0].width]).toEqual([0, 100]);
    expect(layout.bars[1].left).toBeCloseTo(45.833, 3);
    expect(layout.bars[1].width).toBeCloseTo(43.333, 3);
    expect([layout.bands[0].left, layout.bands[0].width]).toEqual([layout.bars[1].left, layout.bars[1].width]);
  });

  it('has nothing to draw until a video is placed', () => {
    expect(timelineLayout(timeline([clip('a', 'waiting'), clip('b', 'not_placed')]))).toBeNull();
  });

  it('draws a single zero-length video without dividing by zero', () => {
    const layout = timelineLayout(timeline([clip('a', 'placed', 5, 5)]))!;
    expect(layout.bars[0].left).toBe(0);
    expect(Number.isFinite(layout.bars[0].width)).toBe(true);
  });
});

describe('statuses and copy', () => {
  it('names every status in Romanian', () => {
    expect(STATUS_LABEL).toEqual({ waiting: 'În așteptare', syncing: 'Se sincronizează', placed: 'Plasat', not_placed: 'Nu l-am găsit în concert', failed: 'Nu l-am putut sincroniza' });
  });

  it('keeps polling only while a video waits or syncs', () => {
    expect(isSyncing(timeline([clip('a', 'placed', 0, 1), clip('b', 'waiting')]))).toBe(true);
    expect(isSyncing(timeline([clip('a', 'placed', 0, 1), clip('b', 'not_placed'), clip('c', 'failed')]))).toBe(false);
  });

  it("translates BE-11's reasons and shows a new one as sent", () => {
    expect(whyNotText('Only one video is placed')).toBe('Doar un videoclip e plasat în concert.');
    expect(whyNotText('Something new')).toBe('Something new');
  });

  it('writes the concert time and the overlap summary', () => {
    expect([concertTime(12.9), concertTime(3734), concertTime(-1)]).toEqual(['00:12', '1:02:14', '00:00']);
    expect(overlapText({ start_s: 12, end_s: 24, clip_ids: ['a', 'b', 'c'] })).toBe('3 clipuri se suprapun 00:12–00:24');
  });
});
