import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { seenPerks } from '../shared/glow';
import type { MyPerks } from '../shared/perks';

vi.mock('./mascot/Mascot', () => ({ Mascot: () => null }));
vi.mock('../shared/perks', async (original) => ({ ...(await original<typeof import('../shared/perks')>()), fetchMyPerks: vi.fn() }));
const { fetchMyPerks } = await import('../shared/perks');
const { CelebrationHost } = await import('./Celebration');

const perks: MyPerks = {
  unlocked: [
    { perk_id: 'bp-badge', festival: 'beachplease', kind: 'digital', effect: 'badge', title: 'Creator Beach, Please! 2027', description: '', code: null, demo: false, used_at: null, unlocked_at: '2027-07-10T21:00:00Z', from_clip_id: null },
    { perk_id: 'bp-charge', festival: 'beachplease', kind: 'festival', effect: null, title: 'Încărcare gratuită a telefonului', description: '', code: 'Q7MZK29D', demo: true, used_at: null, unlocked_at: '2027-07-10T21:00:00Z', from_clip_id: null },
  ],
  locked: [],
};

beforeEach(() => vi.mocked(fetchMyPerks).mockResolvedValue(perks));
afterEach(() => { cleanup(); localStorage.clear(); vi.clearAllMocks(); });

describe('CelebrationHost', () => {
  it('celebrates several new perks in one dialog, then never again once skipped', async () => {
    const { unmount } = render(<CelebrationHost userId="u_ana" />);
    expect(await screen.findByRole('dialog', { name: 'Ai deblocat 2 beneficii!' })).toBeTruthy();
    expect(screen.getAllByRole('button', { name: 'Distribuie' })).toHaveLength(2);
    expect(screen.getByText('Simulat')).toBeTruthy();
    await waitFor(() => expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Mai departe' })));
    fireEvent.keyDown(window, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect([...seenPerks('u_ana')]).toEqual(['bp-badge', 'bp-charge']);
    unmount();
    render(<CelebrationHost userId="u_ana" />);
    await act(async () => { await Promise.resolve(); });
    expect(screen.queryByRole('dialog')).toBeNull();
  });

  it('shows nothing where it is not active (staff, studio)', async () => {
    render(<CelebrationHost userId={null} />);
    await act(async () => { await Promise.resolve(); });
    expect(fetchMyPerks).not.toHaveBeenCalled();
    expect(screen.queryByRole('dialog')).toBeNull();
  });
});
