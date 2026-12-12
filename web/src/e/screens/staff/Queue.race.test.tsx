import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { Queue as QueueData, StaffClip } from '../../../shared/staff';

vi.mock('../../../shared/staff', async (original) => ({ ...(await original<typeof import('../../../shared/staff')>()), fetchQueue: vi.fn() }));
const { fetchQueue } = await import('../../../shared/staff');
const { Queue } = await import('./Queue');

const clip = (id: string, fan: string) => ({ id, fan_label: fan, festival: 'beachplease', original_name: `${id}.mp4`, sync: null, review: null, recorded_at: null, created_at: '2026-07-09T21:41:00Z', posts: [] }) as unknown as StaffClip;
const page = (...clips: StaffClip[]): QueueData => ({ clips, next: null, open_count: clips.length });
function deferred() {
  let resolve!: (q: QueueData) => void;
  return { promise: new Promise<QueueData>((r) => { resolve = r; }), resolve };
}

afterEach(() => { cleanup(); vi.clearAllMocks(); });

describe('Queue, with answers arriving out of order', () => {
  it('drops the answer for a filter that is no longer chosen', async () => {
    const slowNew = deferred();
    const fastRejected = deferred();
    vi.mocked(fetchQueue).mockImplementation((filters) => (filters.status === 'new' ? slowNew.promise : fastRejected.promise));
    render(<Queue />);
    fireEvent.click(screen.getByRole('button', { name: 'Respinse' }));
    await act(async () => { fastRejected.resolve(page(clip('r1', 'Fan #r1'))); });
    await act(async () => { slowNew.resolve(page(clip('n1', 'Fan #n1'), clip('n2', 'Fan #n2'))); });
    expect(screen.getByText(/^Fan #r1 ·/)).toBeTruthy();
    expect(screen.queryByText(/^Fan #n1 ·/)).toBeNull();
  });
});
