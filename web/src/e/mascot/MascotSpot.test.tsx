import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeAll, describe, expect, it, vi } from 'vitest';
import { LINES } from '../../shared/mascot-copy';
import { HIDDEN_KEY, setMascotHidden } from './prefs';

vi.mock('./Mascot', async (importOriginal) => {
  const { createElement } = await import('react');
  return { ...(await importOriginal<typeof import('./Mascot')>()), Mascot: () => createElement('i', { 'data-testid': 'crab' }) };
});
const { MascotSpot } = await import('./MascotSpot');

const SLOW = { timeout: 3000 };   // Glow comes in 1.2 s after the screen
const TWO = [LINES.tipClipsHere, LINES.tipNewClip];

/** A screen with a button the keyboard was on before it went into Glow's bubble. */
function page() {
  const main = document.createElement('main');
  main.className = 'e-screen';
  main.innerHTML = '<button id="before">Clip nou</button><input id="search" />';
  document.body.appendChild(main);
  return { main, before: main.querySelector<HTMLButtonElement>('#before')! };
}
/** Tab from `from` into the bubble's `name` button (focus moves, with `from` as where it came from). */
function tabInto(from: HTMLElement, name: string | RegExp) {
  from.focus();
  const to = screen.getByRole('button', { name });
  to.focus();
  return to;
}

beforeAll(() => {
  globalThis.ResizeObserver ??= class { observe() {} unobserve() {} disconnect() {} } as unknown as typeof ResizeObserver;
});
afterEach(() => {
  cleanup();
  document.body.innerHTML = '';
  setMascotHidden(false);
  localStorage.clear();
});

describe('MascotSpot: what Glow says', () => {
  it('says a line added while it is here after the others, and tells the host every line once they are closed', async () => {
    page();
    const onSaid = vi.fn();
    const { rerender } = render(<MascotSpot place="clips" lines={[LINES.tipClipsHere]} onSaid={onSaid} />);
    await screen.findByText(LINES.tipClipsHere.text, {}, SLOW);
    rerender(<MascotSpot place="clips" lines={[LINES.tipClipsHere, LINES.noClips]} onSaid={onSaid} />);   // the list came back empty
    expect(screen.getByText('1 din 2')).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Mai departe' }));
    expect(screen.getByText(LINES.noClips.text)).toBeTruthy();
    expect(onSaid).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Închide' }));
    expect(onSaid).toHaveBeenCalledWith([LINES.tipClipsHere, LINES.noClips]);
    rerender(<MascotSpot place="clips" lines={[LINES.noClips, LINES.noCrew]} onSaid={onSaid} />);
    expect(screen.queryByText(LINES.noCrew.text)).toBeNull();             // closed: nothing more here
  });

  it('tells the host the lines when the fan hides Glow', async () => {
    page();
    const onSaid = vi.fn();
    render(<MascotSpot place="perks" lines={[LINES.perksHello]} onSaid={onSaid} />);
    await screen.findByText(LINES.perksHello.text, {}, SLOW);
    fireEvent.click(screen.getByRole('button', { name: 'Ascunde-l pe Glow' }));
    expect(onSaid).toHaveBeenCalledWith([LINES.perksHello]);
  });
});

describe('MascotSpot: the bubble and the keyboard', () => {
  it('closes on Escape wherever the keyboard is, and the keyboard goes back where it came from', async () => {
    const { before } = page();
    render(<MascotSpot place="clips" lines={TWO} tips />);
    await screen.findByText(LINES.tipClipsHere.text, {}, SLOW);
    expect(screen.getByRole('button', { name: 'Sari peste sfaturi' })).toBeTruthy();
    tabInto(before, 'Mai departe');
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(screen.queryByText(LINES.tipClipsHere.text)).toBeNull();
    expect(document.activeElement).toBe(before);
    expect(screen.getByTestId('crab')).toBeTruthy();          // the bubble goes, Glow stays
  });

  it('leaves Escape alone when something else took it, or while a dialog is open', async () => {
    const { main } = page();
    render(<MascotSpot place="clips" lines={TWO} tips />);
    await screen.findByText(LINES.tipClipsHere.text, {}, SLOW);
    const search = main.querySelector<HTMLInputElement>('#search')!;
    search.addEventListener('keydown', (e) => e.preventDefault());   // e.g. a field that clears itself on Escape
    fireEvent.keyDown(search, { key: 'Escape' });
    expect(screen.getByText(LINES.tipClipsHere.text)).toBeTruthy();

    const dialog = document.createElement('div');
    dialog.setAttribute('role', 'dialog');
    dialog.getClientRects = () => [new DOMRect(0, 0, 300, 200)] as unknown as DOMRectList;   // on screen (jsdom has no layout)
    document.body.appendChild(dialog);
    fireEvent.keyDown(document.body, { key: 'Escape' });       // the dialog's Escape, not Glow's
    expect(screen.getByText(LINES.tipClipsHere.text)).toBeTruthy();
  });

  it("sends the keyboard to the screen, never to the page's top, when where it came from is gone", async () => {
    const { main, before } = page();
    render(<MascotSpot place="clips" lines={[LINES.noClips]} />);
    await screen.findByText(LINES.noClips.text, {}, SLOW);
    const close = tabInto(before, 'Închide');
    before.remove();
    fireEvent.click(close);
    expect(screen.queryByText(LINES.noClips.text)).toBeNull();
    expect(document.activeElement).toBe(main);
    expect(main.tabIndex).toBe(-1);
  });

  it('hides Glow everywhere with «Ascunde-l pe Glow», puts the keyboard on «Arată-l pe Glow», and brings it back', async () => {
    const { before } = page();
    render(<MascotSpot place="clips" lines={TWO} tips offerShow />);
    await screen.findByText(LINES.tipClipsHere.text, {}, SLOW);
    fireEvent.click(tabInto(before, 'Ascunde-l pe Glow'));
    expect(localStorage.getItem(HIDDEN_KEY)).toBe('1');
    expect(screen.queryByTestId('crab')).toBeNull();
    const show = await screen.findByRole('button', { name: 'Arată-l pe Glow' });
    expect(document.activeElement).toBe(show);
    fireEvent.click(show);
    await waitFor(() => expect(screen.getByTestId('crab')).toBeTruthy());
    expect(localStorage.getItem(HIDDEN_KEY)).toBeNull();
  });

  it('hidden, shows nothing where no «Arată-l pe Glow» is offered, and the keyboard goes back', async () => {
    const { before } = page();
    render(<MascotSpot place="perks" lines={[LINES.perksHello]} />);
    await screen.findByText(LINES.perksHello.text, {}, SLOW);
    fireEvent.click(tabInto(before, 'Ascunde-l pe Glow'));
    expect(document.querySelector('.glow-spot')).toBeNull();
    expect(document.activeElement).toBe(before);
  });
});
