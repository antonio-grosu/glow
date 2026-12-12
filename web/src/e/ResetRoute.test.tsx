import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { resetMockState } from '../shared/mocks/auth';
import { getState, setState } from '../shared/store';
import { App } from './App';

// The 3D worlds need WebGL, which jsdom does not have: every method is a no-op.
const { NoOps } = vi.hoisted(() => ({
  NoOps: class { constructor() { return new Proxy(this, { get: (target, key) => (key in target ? Reflect.get(target, key) : () => undefined) }); } },
}));
vi.mock('./universe', () => ({ Universe: NoOps }));
vi.mock('./core/world', () => ({ CoreWorld: NoOps }));

const MOCK_SESSION = 'glow.mockSession';

beforeEach(() => {
  vi.stubEnv('VITE_API_MOCKS', '1');
  sessionStorage.clear();
  resetMockState();
  setState({ user: null, authChecked: false, demo: false });
});
afterEach(() => { cleanup(); vi.unstubAllEnvs(); location.hash = ''; });

describe('the app on a reset link', () => {
  it('shows the reset screen to a signed-out visitor, without the top bar', async () => {
    location.hash = '#/reset/fan';
    const { container } = render(<App />);
    expect(await screen.findByLabelText('Parola nouă')).toBeTruthy();
    expect(container.querySelector('[data-screen]')?.getAttribute('data-screen')).toBe('reset');
    expect(container.querySelector('header.bar')).toBeNull();
    expect(location.hash).toBe('#/reset/fan');
  });

  it('lets a signed-in user use the link: it signs in to the link’s account and lands on its home', async () => {
    sessionStorage.setItem(MOCK_SESSION, 'u_fan001');   // a fan is signed in on this browser
    location.hash = '#/reset/staff';
    const { container } = render(<App />);
    await waitFor(() => expect(getState().user?.id).toBe('u_fan001'));
    expect(await screen.findByLabelText('Parola nouă')).toBeTruthy();
    expect(location.hash).toBe('#/reset/staff');
    expect(container.querySelector('header.bar')).toBeNull();
    expect(screen.getByText('Andra Popescu').closest('p')?.textContent).toContain('Acum ești conectat ca Andra Popescu');

    fireEvent.change(screen.getByLabelText('Parola nouă'), { target: { value: 'scena-mare-2027' } });
    fireEvent.click(screen.getByRole('button', { name: 'Salvează și intră' }));
    await waitFor(() => expect(location.hash).toBe('#/staff/insights'), { timeout: 3000 });
    expect(getState()).toMatchObject({ user: { id: 'u_staff01', role: 'staff' }, demo: false });
    await waitFor(() => expect(container.querySelector('header.bar')).not.toBeNull());
  });

  it('still sends a signed-in user away from sign-in', async () => {
    sessionStorage.setItem(MOCK_SESSION, 'u_staff01');
    location.hash = '#/login';
    render(<App />);
    await waitFor(() => expect(location.hash).toBe('#/staff/insights'));
  });
});
