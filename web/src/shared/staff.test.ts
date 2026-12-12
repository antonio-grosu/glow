import { afterEach, beforeEach, describe, expect, it } from 'vitest';
import { answerFromMocks } from './mocks';
import { staffMocks } from './mocks/staff';
import { noteProblem, queueUrl, statusOf, withReview, withSaved, type Queue, type StaffClip } from './staff';

const NOW = '2026-12-12T18:00:00Z';
const clip = (id: string, review: StaffClip['review'] = null) => ({ id, review }) as StaffClip;
const queue = (): Queue => ({ clips: [clip('a'), clip('b'), clip('c', { status: 'approved', note: null, by: { display_name: 'Ana' }, at: NOW })], next: null, open_count: 2 });

describe('withReview (optimistic)', () => {
  it('reviews the clip and drops the counter when a new clip is decided', () => {
    const after = withReview(queue(), 'a', 'approved', '  bun  ', 'Ana', { status: null, festival: null }, NOW);
    expect(after.open_count).toBe(1);
    expect(after.clips[0].review).toEqual({ status: 'approved', note: 'bun', by: { display_name: 'Ana' }, at: NOW });
  });
  it('keeps the counter when a decided clip changes its mind', () => {
    expect(withReview(queue(), 'c', 'rejected', '', 'Ana', { status: null, festival: null }, NOW).open_count).toBe(2);
  });
  it('takes the clip out of a status filter it no longer matches', () => {
    expect(withReview(queue(), 'a', 'rejected', '', 'Ana', { status: 'new', festival: null }, NOW).clips.map((c) => c.id)).toEqual(['b', 'c']);
    expect(withReview(queue(), 'a', 'rejected', '', 'Ana', { status: 'rejected', festival: null }, NOW).clips.map((c) => c.id)).toEqual(['a', 'b', 'c']);
  });
  it('leaves the queue alone for a clip it does not have, and never counts below 0', () => {
    expect(withReview(queue(), 'zzz', 'approved', '', 'Ana', { status: null, festival: null }, NOW)).toEqual(queue());
    expect(withReview({ ...queue(), open_count: 0 }, 'a', 'approved', '', 'Ana', { status: null, festival: null }, NOW).open_count).toBe(0);
  });
  it('a blank note is no note, and the server copy replaces the optimistic one', () => {
    expect(withReview(queue(), 'a', 'approved', '   ', null, { status: null, festival: null }, NOW).clips[0].review!.note).toBeNull();
    const saved = clip('a', { status: 'approved', note: null, by: { display_name: 'Ana P.' }, at: '2026-12-12T18:00:01Z' });
    expect(withSaved(queue(), saved).clips[0]).toBe(saved);
    expect(statusOf(clip('x'))).toBe('new');
  });
});

describe('filters and the note', () => {
  it('builds the queue URL from the filters and the cursor', () => {
    expect(queueUrl({ status: null, festival: null })).toBe('/api/staff/clips?limit=20');
    expect(queueUrl({ status: 'new', festival: 'galaxia' }, 'c_9')).toBe('/api/staff/clips?limit=20&status=new&festival=galaxia&before=c_9');
  });
  it('allows a note of at most 500 characters after trimming', () => {
    expect(noteProblem(`  ${'x'.repeat(500)}  `)).toBeNull();
    expect(noteProblem('x'.repeat(501))).toBe('Nota poate avea cel mult 500 de caractere.');
  });
});

describe('the mocks follow the BE-15 contract', () => {
  beforeEach(() => sessionStorage.setItem('glow.mockSession', 'u_staff01'));
  afterEach(() => sessionStorage.clear());
  const get = async (url: string) => { const r = (await answerFromMocks(url, {}, staffMocks))!; return { status: r.status, body: await r.json() }; };

  it('filters by status and festival, and counts what is open whatever the filters', async () => {
    const all = await get('/api/staff/clips?limit=20');
    const galaxiaNew = await get('/api/staff/clips?limit=20&status=new&festival=galaxia');
    expect(all.body.clips).toHaveLength(7);
    expect(galaxiaNew.body.clips.map((c: StaffClip) => c.original_name)).toEqual(['fan_05.mp4']);
    expect(galaxiaNew.body.open_count).toBe(all.body.open_count);
  });
  it('pages with a cursor', async () => {
    const first = await get('/api/staff/clips?limit=3');
    const second = await get(`/api/staff/clips?limit=3&before=${first.body.next}`);
    expect(second.body.clips[0].id).not.toBe(first.body.clips[2].id);
  });
  it('answers a fan with 403 forbidden', async () => {
    sessionStorage.setItem('glow.mockSession', 'u_fan001');
    expect((await get('/api/staff/workload')).status).toBe(403);
  });
});
