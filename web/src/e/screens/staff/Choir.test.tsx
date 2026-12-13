import { getState, setState } from '../../../shared/store';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { Choir } from './Choir';
import { fetchChoirRuns, fetchCoverage, choirRunToFollow, type Coverage } from '../../../shared/choir';
import { listEvents } from '../../../shared/events';

vi.mock('../../../shared/events', async (original) => ({ ...await original<typeof import('../../../shared/events')>(), listEvents: vi.fn() }));
vi.mock('../../../shared/choir', async (original) => ({ ...await original<typeof import('../../../shared/choir')>(), fetchChoirRuns: vi.fn(), fetchCoverage: vi.fn(), choirRunToFollow: vi.fn() }));
const covered: Coverage = { part: { section: 'chorus', from_s: 14, to_s: 20, artist: 'Yeat', song: 'Talk' }, phones: 6, usable: 5, why_not: null };
beforeEach(() => {
  location.hash = '#/staff/choir';
  vi.mocked(listEvents).mockResolvedValue([{ id: 'ev_1', festival: 'beachplease', stage: 'Stage', night: 'Noaptea 1', starts_at: '', ends_at: '', sets: [], reference: { id: 'r1', kind: 'video', status: 'ready', duration_s: 100, recording_started_at: '', processing_s: null, covers: null, error: null } }]);
  vi.mocked(fetchCoverage).mockResolvedValue(covered);
  vi.mocked(fetchChoirRuns).mockResolvedValue([]);
  vi.mocked(choirRunToFollow).mockResolvedValue('choir_new');
});
afterEach(() => { cleanup(); vi.clearAllMocks(); });

it('starts the selected section and opens its studio with the event', async () => {
  render(<Choir />);
  await screen.findByText('5 telefoane acoperă refrenul · 1 telefon nu poate fi folosit');
  fireEvent.click(screen.getByRole('button', { name: 'Fă clipul CHOIR' }));
  await waitFor(() => expect(location.hash).toBe('#/studio/choir_new?choir=ev_1'));
  expect(choirRunToFollow).toHaveBeenCalledWith('ev_1', { section: 'chorus' });
});

it('disables starting with one phone and explains why', async () => {
  vi.mocked(fetchCoverage).mockResolvedValue({ ...covered, phones: 1, usable: 1, why_not: 'only one' });
  render(<Choir />);
  await screen.findByText('Doar un telefon a filmat refrenul.');
  expect((screen.getByRole('button', { name: 'Fă clipul CHOIR' }) as HTMLButtonElement).disabled).toBe(true);
});

it('does not send an invalid time interval to coverage or start', async () => {
  render(<Choir />);
  await screen.findByText('5 telefoane acoperă refrenul · 1 telefon nu poate fi folosit');
  fireEvent.change(screen.getByLabelText('Alege partea'), { target: { value: 'time' } });
  fireEvent.change(screen.getByLabelText('De la (m:ss)'), { target: { value: 'bad' } });
  await screen.findByText('Scrie un interval valid, cu sfârșitul după început.');
  expect((screen.getByRole('button', { name: 'Fă clipul CHOIR' }) as HTMLButtonElement).disabled).toBe(true);
  expect(fetchCoverage).not.toHaveBeenCalledWith('ev_1', { from_s: NaN, to_s: 20 });
});

it('keeps start failures visible and permits another attempt', async () => {
  vi.mocked(choirRunToFollow).mockRejectedValue(new Error('offline'));
  render(<Choir />);
  await screen.findByText('5 telefoane acoperă refrenul · 1 telefon nu poate fi folosit');
  fireEvent.click(screen.getByRole('button', { name: 'Fă clipul CHOIR' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Ceva n-a mers');
  expect((screen.getByRole('button', { name: 'Fă clipul CHOIR' }) as HTMLButtonElement).disabled).toBe(false);
});

it('restores the event festival from the result return link', async () => {
  const previous = getState().festival;
  setState({ festival: 'galaxia' });
  location.hash = '#/staff/choir?event=ev_1&festival=beachplease';
  render(<Choir />);
  await screen.findByText('5 telefoane acoperă refrenul · 1 telefon nu poate fi folosit');
  expect(listEvents).toHaveBeenCalledWith('beachplease');
  expect((screen.getByLabelText('Festival') as HTMLSelectElement).value).toBe('beachplease');
  setState({ festival: previous });
});
