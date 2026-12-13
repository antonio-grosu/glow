import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Insights } from './Insights';

beforeEach(() => { vi.stubEnv('VITE_API_MOCKS', '1'); vi.stubGlobal('fetch', vi.fn()); sessionStorage.setItem('glow.mockSession', 'u_staff01'); });
afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.unstubAllGlobals(); sessionStorage.clear(); });

const wait = { timeout: 3000 };
const click = async (name: string) => {
  await act(async () => { fireEvent.click(screen.getByRole('button', { name })); await new Promise((r) => setTimeout(r, 400)); });
};
const active = () => screen.getByRole('figure', { name: 'Setările active' });
const history = () => screen.getByRole('figure', { name: 'Istoric' });

describe('ECHO recomandă', () => {
  it('says there is not enough real data for a proposal', async () => {
    render(<Insights />);
    await screen.findByText(/Versiunea 0 · regulile de azi/, {}, wait);
    fireEvent.click(screen.getByRole('button', { name: 'Date reale' }));
    await click('Generează propunerea');
    expect(screen.getByRole('alert').textContent).toBe('ECHO nu are încă destule date pentru o propunere: fiecare grup comparat are nevoie de cel puțin 5 clipuri.');
    expect(screen.queryByRole('button', { name: 'Aplică' })).toBeNull();
  });

  it('proposes from the simulated data, applies after a confirmation, shows it active and SIMULAT, and reverts it', async () => {
    render(<Insights />);
    await screen.findByText(/Versiunea 0 · regulile de azi/, {}, wait);
    expect(within(active()).queryByText('SIMULAT')).toBeNull();
    expect(within(active()).queryByRole('button', { name: 'Revino' })).toBeNull();
    expect(within(history()).getByText('Încă nu s-a aplicat nicio propunere.')).toBeTruthy();

    await click('Generează propunerea');
    const cards = document.querySelectorAll('.rec-card');
    expect(cards).toHaveLength(4);
    for (const card of cards) expect(card.textContent).toContain('SIMULAT');
    expect(cards[1].textContent).toContain('2 bătăi');   // shot_beats is never proposed (BE-27): today's value, no n
    expect(cards[1].textContent).toContain('Grupuri comparate: sub 1 s · 1–2 s · 2–4 s · peste 4 s');
    expect(cards[1].textContent).not.toContain('clipuri ·');
    expect(cards[2].textContent).toContain('15 s');
    expect(cards[2].textContent).toContain('Grupuri comparate: până la 15 s · 15–30 s · 30–60 s · peste 60 s · 188 de clipuri · 1,1× față de toate clipurile');

    fireEvent.click(screen.getByRole('button', { name: 'Aplică' }));
    fireEvent.click(screen.getByRole('button', { name: 'Renunță' }));
    expect(within(active()).getByText(/Versiunea 0/)).toBeTruthy();
    fireEvent.click(screen.getByRole('button', { name: 'Aplică' }));
    expect(screen.getByText(/Aplici versiunea 1, făcută din date simulate\?/)).toBeTruthy();
    await click('Da, aplică');
    await within(active()).findByText(/Versiunea 1/, {}, wait);
    expect(screen.getByRole('status').textContent).toBe('Versiunea 1 e activă: fiecare montaj nou o folosește.');
    expect(within(active()).getByText('SIMULAT')).toBeTruthy();
    expect(within(active()).getByText(/Aplicată de Ana la/)).toBeTruthy();
    expect(within(history()).getByText('ACTIVĂ')).toBeTruthy();
    expect(document.querySelector('.rec-card')).toBeNull();

    await click('Revino');
    await within(active()).findByText(/Versiunea 0 · regulile de azi/, {}, wait);
    expect(within(history()).queryByText('ACTIVĂ')).toBeNull();
    expect(within(history()).getByText(/Anulată de/)).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe('Versiunea anterioară e activă din nou.');

    await click('Generează propunerea');
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('tells a fan only the festival team has access', async () => {
    sessionStorage.setItem('glow.mockSession', 'u_fan001');
    render(<Insights />);
    expect((await screen.findByText(/Setările active nu s-au încărcat/, {}, wait)).textContent).toContain('Doar echipa festivalului are acces aici.');
  });
});
