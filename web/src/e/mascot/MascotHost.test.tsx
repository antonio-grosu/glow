import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { LINES } from '../../shared/mascot-copy';
import type { MyPerks, UnlockedPerk } from '../../shared/perks';
import { setState } from '../../shared/store';

// the crab itself is three.js (no WebGL in jsdom): a stand-in that shows its mood and glow level
vi.mock('./Mascot', async (importOriginal) => {
  const { createElement } = await import('react');
  return {
    ...(await importOriginal<typeof import('./Mascot')>()),
    Mascot: (p: { mood?: string; glow?: number }) => createElement('i', { 'data-testid': 'crab', 'data-mood': p.mood, 'data-glow': p.glow }),
  };
});
vi.mock('../../shared/perks', async (original) => ({ ...(await original<typeof import('../../shared/perks')>()), fetchMyPerks: vi.fn() }));
const { fetchMyPerks } = await import('../../shared/perks');
const { MascotHost } = await import('./MascotHost');

const SLOW = { timeout: 3000 };   // Glow comes in 1.2 s after the screen
const unlocked = (n: number): MyPerks => ({
  unlocked: Array.from({ length: n }, (_, i): UnlockedPerk => ({
    perk_id: `p${i}`, festival: 'beachplease', kind: 'digital', effect: 'badge', title: `Perk ${i}`, description: '', code: null, demo: false,
    used_at: null, unlocked_at: '2027-07-10T21:00:00Z', from_clip_id: null,
  })),
  locked: [],
});

/** App.tsx's root for `screen`, with the screen's own markup inside. */
function app(screenName: string, inner = '') {
  const root = document.createElement('div');
  root.id = 'root';
  root.innerHTML = `<div class="e-root" data-screen="${screenName}"><main class="e-screen">${inner}</main></div>`;
  document.body.appendChild(root);
  return root.querySelector('.e-root')!;
}
const glowSpot = () => document.querySelector('.glow-spot');
const nothingFor = (ms: number) => new Promise((done) => setTimeout(done, ms));

beforeAll(() => {
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
});
afterEach(() => {
  cleanup();
  document.body.innerHTML = '';
  localStorage.clear();
  setState({ user: null });
  vi.mocked(fetchMyPerks).mockReset();
});
afterAll(() => vi.restoreAllMocks());

describe('MascotHost: where Glow appears', () => {
  it('comes to Clipurile mele with its first tip, standing, and leaves when the screen turns to staff', async () => {
    const root = app('clips', '<section class="probes-legend"></section>');
    render(<MascotHost />);
    expect(await screen.findByText(LINES.tipClipsHere.text, {}, SLOW)).toBeTruthy();
    expect(screen.getByTestId('crab').dataset.mood).toBe('idle');
    root.setAttribute('data-screen', 'staff');
    await waitFor(() => expect(glowSpot()).toBeNull());
  });

  it('never appears on staff screens or the terms gate', async () => {
    const root = app('staff', '<section class="queue"></section>');
    render(<MascotHost />);
    await nothingFor(1500);
    expect(glowSpot()).toBeNull();
    root.setAttribute('data-screen', 'terms');
    await nothingFor(1500);
    expect(glowSpot()).toBeNull();
    expect(screen.queryByTestId('crab')).toBeNull();
  });

  it('stays away while a dialog is open (the perks celebration), comes in once it closes, and leaves when one opens', async () => {
    app('clips', '<section class="probes-legend"></section><div class="celebration" role="dialog" aria-modal="true"></div>');
    render(<MascotHost />);
    await nothingFor(1500);
    expect(glowSpot()).toBeNull();
    document.querySelector('.celebration')!.remove();
    expect(await screen.findByText(LINES.tipClipsHere.text, {}, SLOW)).toBeTruthy();

    const leave = document.createElement('div');
    leave.setAttribute('role', 'alertdialog');      // e.g. Crew's "Ieși din crew?" or PostLink's confirmation
    document.querySelector('main')!.appendChild(leave);
    await waitFor(() => expect(glowSpot()).toBeNull());
  });

  it("greets the fan on Perks, glowing at the fan's level", async () => {
    setState({ user: { id: 'u_ana', role: 'fan', display_name: 'Ana', email_masked: 'a***@glow.ro' } });
    vi.mocked(fetchMyPerks).mockResolvedValue(unlocked(6));          // 6 real unlocks: Supernova, level 3
    app('perks', '<section class="perks-panel"><div class="sky"></div></section>');
    render(<MascotHost />);
    expect(await screen.findByText(LINES.perksHello.text, {}, SLOW)).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId('crab').dataset.glow).toBe('3'));
    expect(screen.getByTestId('crab').dataset.mood).toBe('celebrate');   // one hop, then it stands
  });

  it('says what lights the first star on an empty Perks, dim, but never below the level this device has shown', async () => {
    setState({ user: { id: 'u_ana', role: 'fan', display_name: 'Ana', email_masked: 'a***@glow.ro' } });
    vi.mocked(fetchMyPerks).mockResolvedValue(unlocked(0));
    app('perks', '<section class="perks-panel"><p class="crew-empty">Încă nu ai stele aprinse. <button class="lnk">Clipurile mele</button></p><div class="sky"></div></section>');
    const { unmount } = render(<MascotHost />);
    expect(await screen.findByText(LINES.noPerks.text, {}, SLOW)).toBeTruthy();
    expect(screen.getByTestId('crab').dataset.glow).toBe('0');
    expect(screen.getByTestId('crab').dataset.mood).toBe('idle');
    unmount();

    localStorage.setItem('glow.level.u_ana', '2');                   // FE-19: Stea was shown here before
    render(<MascotHost />);
    await waitFor(() => expect(screen.getByTestId('crab').dataset.glow).toBe('2'), SLOW);
  });

  it("says what to do first on an empty Crew, and stays off a crew's own screen", async () => {
    const root = app('crew', '<section class="crew-panel"><p class="crew-empty">Încă nu ești în niciun crew.</p><ul class="crew-list"></ul></section>');
    render(<MascotHost />);
    expect(await screen.findByText(LINES.noCrew.text, {}, SLOW)).toBeTruthy();
    root.querySelector('.crew-empty')!.remove();
    root.querySelector('.crew-list')!.innerHTML = '<li><button>Gașca de la gard</button></li>';
    await waitFor(() => expect(glowSpot()).toBeNull());
  });
});
