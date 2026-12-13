import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { LINES } from '../../shared/mascot-copy';
import type { MyPerks, UnlockedPerk } from '../../shared/perks';
import { setState } from '../../shared/store';
import { forgetMascotMemory } from './prefs';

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
const ANA = { id: 'u_ana', role: 'fan' as const, display_name: 'Ana', email_masked: 'a***@glow.ro' };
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
/** The host reads the page on the frame after a change: let two frames pass. */
const frames = () => act(() => new Promise<void>((done) => requestAnimationFrame(() => requestAnimationFrame(() => done()))));

const EMPTY_CLIPS_CARD = '<div class="cards"><button class="card new"><b>Clip nou</b><span>Niciun clip încă</span></button></div>';
const EMPTY_CLIPS = `<section class="clips-panel"><div class="filters"><button>Toate<i>0</i></button><button>Fără GLOW<i>2</i></button></div>${EMPTY_CLIPS_CARD}</section><section class="probes-legend"></section>`;

beforeAll(() => {
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
});
afterEach(() => {
  cleanup();
  document.body.innerHTML = '';
  localStorage.clear();
  sessionStorage.clear();
  forgetMascotMemory();
  setState({ user: null });
  vi.mocked(fetchMyPerks).mockReset();
});
afterAll(() => vi.restoreAllMocks());

const PERKS = '<section class="perks-panel"><div class="sky"></div></section>';

describe('MascotHost: where Glow appears', () => {
  it('comes to Perks once they load, and leaves when the screen turns to staff', async () => {
    const root = app('perks', PERKS);
    render(<MascotHost />);
    expect(await screen.findByText(LINES.perksHello.text, {}, SLOW)).toBeTruthy();
    root.setAttribute('data-screen', 'staff');
    await waitFor(() => expect(glowSpot()).toBeNull());
  });

  it('never appears on Clipurile mele, an empty Crew or the result: Glow and its tips belong to Perks', async () => {
    const root = app('clips', EMPTY_CLIPS);
    render(<MascotHost />);
    await frames();
    expect(glowSpot()).toBeNull();            // the page is read as the host mounts; a spot would be there at once
    root.setAttribute('data-screen', 'crew');
    root.querySelector('main')!.innerHTML = '<section class="crew-panel"><p class="crew-empty">Încă nu ești în niciun crew.</p></section>';
    await frames();
    expect(glowSpot()).toBeNull();
    root.setAttribute('data-screen', 'result');
    root.setAttribute('data-result', '1');
    root.querySelector('main')!.innerHTML = '<section class="result"><div class="pair"></div></section>';
    await frames();
    expect(glowSpot()).toBeNull();
  });

  it('never appears on staff screens or the terms gate, and does once the screen is Perks', async () => {
    const root = app('staff', '<section class="queue"></section>');
    render(<MascotHost />);
    expect(glowSpot()).toBeNull();
    root.setAttribute('data-screen', 'terms');
    await frames();
    expect(glowSpot()).toBeNull();
    root.setAttribute('data-screen', 'perks');  // the same watch does bring Glow to Perks
    root.querySelector('main')!.innerHTML = PERKS;
    await waitFor(() => expect(glowSpot()).not.toBeNull());
  });

  it('stays away while a dialog is open (the perks celebration), comes in once it closes, and leaves when one opens', async () => {
    app('perks', `${PERKS}<div class="celebration" role="dialog" aria-modal="true"></div>`);
    render(<MascotHost />);
    expect(glowSpot()).toBeNull();
    await frames();
    expect(glowSpot()).toBeNull();
    document.querySelector('.celebration')!.remove();
    expect(await screen.findByText(LINES.perksHello.text, {}, SLOW)).toBeTruthy();

    const leave = document.createElement('div');
    leave.setAttribute('role', 'alertdialog');      // e.g. a confirmation
    document.querySelector('main')!.appendChild(leave);
    await waitFor(() => expect(glowSpot()).toBeNull());
  });

  it('offers "Arată-l pe Glow" on Perks after the fan hides it', async () => {
    app('perks', PERKS);
    render(<MascotHost />);
    expect(await screen.findByText(LINES.perksHello.text, {}, SLOW)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Ascunde-l pe Glow' }));
    expect(await screen.findByRole('button', { name: 'Arată-l pe Glow' })).toBeTruthy();
    expect(screen.queryByTestId('crab')).toBeNull();
  });
});

describe('MascotHost: Perks and the glow level', () => {
  it("greets the fan on Perks, glowing at the fan's level, and once closed, not on every return", async () => {
    setState({ user: ANA });
    vi.mocked(fetchMyPerks).mockResolvedValue(unlocked(6));          // 6 real unlocks: Supernova, level 3
    const root = app('perks', '<section class="perks-panel"><div class="sky"></div></section>');
    render(<MascotHost />);
    expect(await screen.findByText(LINES.perksHello.text, {}, SLOW)).toBeTruthy();
    await waitFor(() => expect(screen.getByTestId('crab').dataset.glow).toBe('3'));
    expect(screen.getByTestId('crab').dataset.mood).toBe('celebrate');   // one hop, then it stands
    fireEvent.click(screen.getByRole('button', { name: 'Închide' }));

    const panel = root.querySelector('.perks-panel')!;
    panel.innerHTML = '<p class="clips-state" role="status">Se încarcă perks-urile…</p>';   // back from a star: Perks loads again
    await waitFor(() => expect(glowSpot()).toBeNull());
    panel.innerHTML = '<div class="sky"></div>';
    await waitFor(() => expect(screen.getByTestId('crab')).toBeTruthy(), SLOW);
    expect(screen.queryByText(LINES.perksHello.text)).toBeNull();
  });

  it('says what lights the first star on an empty Perks, dim, but never below the level this device has shown', async () => {
    setState({ user: ANA });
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

  it('says that perks come soon where the festival has none yet', async () => {
    app('perks', '<section class="perks-panel"><p class="crew-empty">Perks în curând.</p></section>');
    render(<MascotHost />);
    expect(await screen.findByText(LINES.perksSoon.text, {}, SLOW)).toBeTruthy();
  });

  it('keeps the designed look while the level is unknown (demo, offline, nothing shown here yet)', async () => {
    setState({ user: { ...ANA, id: 'demo' } });
    vi.mocked(fetchMyPerks).mockRejectedValue(new Error('backend unavailable'));
    app('perks', PERKS);
    render(<MascotHost />);
    await screen.findByTestId('crab', {}, SLOW);
    expect(screen.getByTestId('crab').dataset.glow).toBeUndefined();   // no level: Mascot shows level 1, as designed
  });

  it('keeps the last level while it asks again on the next visit to Perks: the light never dips', async () => {
    setState({ user: ANA });
    vi.mocked(fetchMyPerks).mockResolvedValueOnce(unlocked(6)).mockReturnValueOnce(new Promise(() => {}));   // the 2nd never answers
    const root = app('perks', PERKS);
    render(<MascotHost />);
    await waitFor(() => expect(screen.getByTestId('crab').dataset.glow).toBe('3'), SLOW);
    root.setAttribute('data-screen', 'clips');                         // away from Perks: no Glow
    root.querySelector('main')!.innerHTML = '<section class="clips-panel"></section>';
    await waitFor(() => expect(glowSpot()).toBeNull());
    root.setAttribute('data-screen', 'perks');                         // and back
    root.querySelector('main')!.innerHTML = PERKS;
    await waitFor(() => expect(screen.getByTestId('crab')).toBeTruthy(), SLOW);
    expect(vi.mocked(fetchMyPerks)).toHaveBeenCalledTimes(2);
    expect(screen.getByTestId('crab').dataset.glow).toBe('3');        // not this device's stored 0 while it asks
  });
});
