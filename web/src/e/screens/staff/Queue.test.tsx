import { act, cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Queue } from './Queue';

beforeEach(() => {
  vi.stubEnv('VITE_API_MOCKS', '1');
  vi.stubGlobal('fetch', vi.fn());
  sessionStorage.setItem('glow.mockSession', 'u_staff01');
  vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
  vi.spyOn(HTMLMediaElement.prototype, 'pause').mockImplementation(() => {});
});
afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.unstubAllGlobals(); vi.restoreAllMocks(); sessionStorage.clear(); });

const counter = () => document.querySelector('.hud-h em')!.textContent;
const open = async (name: string) => {
  const label = await screen.findByText(new RegExp(`^${name} ·`), {}, { timeout: 10000 });
  fireEvent.click(label.closest('button')!);
};
const listed = () => [...document.querySelectorAll('.queue-list li button b')].length;

describe('Queue', { timeout: 20000 }, () => {
  it('approves at once: the counter drops and the clip leaves the "Noi" list; the server keeps it', async () => {
    render(<Queue />);
    await screen.findByText('Fan #3f9a · Beach, Please! · 10 iul. · 00:46', {}, { timeout: 10000 });
    expect(counter()).toBe('4 de revizuit');
    expect(listed()).toBe(4);
    await open('Fan #b21c');
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Aprobă pentru repostare' })); });
    expect(counter()).toBe('3 de revizuit');
    expect(listed()).toBe(3);
    await act(async () => { await new Promise((r) => setTimeout(r, 500)); });
    expect(counter()).toBe('3 de revizuit');
    expect(screen.queryByRole('alert')).toBeNull();
  });

  it('rolls back when saving fails, and says so', async () => {
    render(<Queue />);
    await open('Fan #77e0');
    const before = counter();
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Respinge' })); await new Promise((r) => setTimeout(r, 500)); });
    expect(counter()).toBe(before);
    expect(screen.getByRole('alert').textContent).toBe('Decizia nu a fost salvată. Ceva n-a mers. Încearcă din nou.');
    expect(within(document.querySelector('.queue-list')! as HTMLElement).getByText(/Fan #77e0/)).toBeTruthy();
  });

  it('shows the team\'s shares', async () => {
    render(<Queue />);
    fireEvent.click(await screen.findByRole('button', { name: 'Echipa' }, { timeout: 10000 }));
    const rows = await screen.findAllByRole('row', {}, { timeout: 10000 });
    expect(rows.map((r) => r.textContent)).toContain('Mihaiactiv34');
  });
});
