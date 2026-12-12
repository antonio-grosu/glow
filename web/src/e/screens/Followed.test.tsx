import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { clipFilters } from './Clips';
import { FollowedView, useFollowed } from './Followed';
import type { ClipSummary } from '../../shared/clips';

beforeEach(() => { vi.stubEnv('VITE_API_MOCKS', '1'); vi.stubGlobal('fetch', vi.fn()); });
afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

function Screen() {
  return <FollowedView {...useFollowed()} />;
}

describe('clipFilters', () => {
  const clip = (status: ClipSummary['status'], ok: boolean | null) => ({ status, ok }) as ClipSummary;

  it('counts the clips per status and ends with the posts made without GLOW', () => {
    const filters = clipFilters([clip('finished', true), clip('processing', null), clip('finished', false)], 4);
    expect(filters.map(([key, , n]) => [key, n])).toEqual([['all', 3], ['working', 1], ['ready', 1], ['failed', 1], ['external', 4]]);
    expect(filters[4][1]).toBe('Fără GLOW');
  });

  it('shows no count for the posts made without GLOW until they are loaded', () => {
    expect(clipFilters([], null)[4][2]).toBeNull();
  });
});

describe('FollowedView', () => {
  it('lists the seeded post with its tag, then follows a new TikTok and opens its stats', async () => {
    render(<Screen />);
    expect(await screen.findByText('@andra.cst', {}, { timeout: 3000 })).toBeTruthy();
    expect(screen.getAllByText('fără GLOW').length).toBe(1);
    expect(screen.getByText('Doar pentru statistici: postările fără GLOW nu contează la perks.')).toBeTruthy();

    fireEvent.change(screen.getByLabelText('Urmărește un TikTok postat fără GLOW'), { target: { value: 'uite https://www.tiktok.com/@mara.bp/video/7300000000000000456 !' } });
    fireEvent.click(screen.getByRole('button', { name: 'Urmărește' }));
    expect(await screen.findByText('@mara.bp', {}, { timeout: 3000 })).toBeTruthy();
    const detail = screen.getByRole('region', { name: 'Postarea urmărită' });
    expect(await within(detail).findByText('vizualizări', {}, { timeout: 3000 })).toBeTruthy();
    expect(within(detail).getAllByText('simulat').length).toBeGreaterThan(0);
    const card = screen.getByText('@mara.bp').closest('button')!;
    await waitFor(() => expect(card.textContent).toMatch(/vizualizări · .* distribuiri/), { timeout: 3000 });
  });

  it('says a video is already followed', async () => {
    render(<Screen />);
    await screen.findByText('@andra.cst', {}, { timeout: 3000 });
    fireEvent.change(screen.getByLabelText('Urmărește un TikTok postat fără GLOW'), { target: { value: 'https://www.tiktok.com/@andra.cst/video/7300000000000000123' } });
    fireEvent.click(screen.getByRole('button', { name: 'Urmărește' }));
    expect((await screen.findByRole('alert', {}, { timeout: 3000 })).textContent).toBe('Urmărești deja această postare.');
  });

  it('refuses text with no TikTok video link before asking the server', async () => {
    render(<Screen />);
    await screen.findByText('@andra.cst', {}, { timeout: 3000 });
    fireEvent.change(screen.getByLabelText('Urmărește un TikTok postat fără GLOW'), { target: { value: 'https://www.instagram.com/reel/abc' } });
    fireEvent.click(screen.getByRole('button', { name: 'Urmărește' }));
    expect(screen.getByRole('alert').textContent).toMatch(/TikTok/);
  });

  it('stops following only after the confirmation', async () => {
    render(<Screen />);
    await screen.findByText('@andra.cst', {}, { timeout: 3000 });
    fireEvent.change(screen.getByLabelText('Urmărește un TikTok postat fără GLOW'), { target: { value: 'https://www.tiktok.com/@ioana.bp/video/7300000000000000789' } });
    fireEvent.click(screen.getByRole('button', { name: 'Urmărește' }));
    expect(await screen.findByText('@ioana.bp', {}, { timeout: 3000 })).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Nu mai urmări' }));
    expect(screen.getByText('@ioana.bp')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Da, nu mai urmări' }));
    await waitFor(() => expect(screen.queryByText('@ioana.bp')).toBeNull(), { timeout: 3000 });
    expect(screen.getByText('@andra.cst')).toBeTruthy();
  });
});
