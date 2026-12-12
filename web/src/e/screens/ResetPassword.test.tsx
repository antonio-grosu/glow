import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { getState, setState } from '../../shared/store';
import { LINK_SENT } from '../../shared/passwordReset';
import { ForgotPassword } from './ForgotPassword';
import { Login } from './Login';
import { ResetPassword } from './ResetPassword';

// The screens' frame only: the 3D universe needs WebGL, which jsdom does not have.
vi.mock('../App', () => ({ useUniverse: () => null, Hud: ({ children }: { children: ReactNode }) => <section>{children}</section> }));

const STRONG = 'plaja-la-mare-2027';
const typePassword = (value: string) => fireEvent.change(screen.getByLabelText('Parola nouă'), { target: { value } });
const save = () => fireEvent.click(screen.getByRole('button', { name: 'Salvează și intră' }));

beforeEach(() => {
  vi.stubEnv('VITE_API_MOCKS', '1');   // the BE-21 mocks answer, with their 300 ms latency
  sessionStorage.clear();
  setState({ user: null, authChecked: true, demo: false });
});
afterEach(() => { cleanup(); vi.unstubAllEnvs(); });

describe('Am uitat parola', () => {
  it('shows the same confirmation whether or not the email has an account', async () => {
    for (const email of ['fan@glow.ro', 'nimeni@glow.ro']) {
      render(<ForgotPassword initialEmail={email} onBack={() => {}} />);
      expect(screen.getByLabelText('Email')).toHaveProperty('value', email);
      fireEvent.click(screen.getByRole('button', { name: 'Trimite linkul' }));
      expect((await screen.findByRole('status')).textContent).toBe(LINK_SENT);
      cleanup();
    }
  });

  it('shows the invalid_email copy and sends nothing', async () => {
    render(<ForgotPassword onBack={() => {}} />);
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'ana@gmail' } });
    fireEvent.click(screen.getByRole('button', { name: 'Trimite linkul' }));
    expect((await screen.findByRole('alert')).textContent).toBe('Adresa de email nu e validă.');
    expect(screen.queryByRole('status')).toBeNull();
  });

  it('goes back to sign-in with the email typed', () => {
    const onBack = vi.fn();
    render(<ForgotPassword initialEmail="ana@gmail.com" onBack={onBack} />);
    fireEvent.click(screen.getByRole('button', { name: 'Înapoi la intrare' }));
    expect(onBack).toHaveBeenCalledWith('ana@gmail.com');
  });

  it('opens from the sign-in form with the email already typed, and only there', () => {
    render(<Login />);
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'fan@glow.ro' } });
    fireEvent.click(screen.getByRole('tab', { name: 'Creează cont' }));
    expect(screen.queryByRole('button', { name: 'Am uitat parola' })).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Intră' }));
    fireEvent.click(screen.getByRole('button', { name: 'Am uitat parola' }));
    expect(screen.getByRole('heading', { name: 'Am uitat parola' })).toBeTruthy();
    expect(screen.getByLabelText('Email')).toHaveProperty('value', 'fan@glow.ro');
    fireEvent.click(screen.getByRole('button', { name: 'Înapoi la intrare' }));
    expect(screen.getByRole('button', { name: 'Intră în univers' })).toBeTruthy();
  });
});

describe('#/reset/<token>', () => {
  it('shows the rules while typing and hides or shows the password', () => {
    render(<ResetPassword token="fan" />);
    const rules = () => screen.getAllByRole('listitem').map((li) => li.textContent);
    expect(rules()[0]).toContain('cel puțin 8 caractere (încă nu)');
    expect(screen.getByRole('button', { name: 'Salvează și intră' })).toHaveProperty('disabled', true);
    typePassword(STRONG);
    expect(rules()[0]).toBe('✓ cel puțin 8 caractere');
    expect(screen.getByLabelText('Parola nouă')).toHaveProperty('type', 'password');
    fireEvent.click(screen.getByRole('button', { name: 'Arată' }));
    expect(screen.getByLabelText('Parola nouă')).toHaveProperty('type', 'text');
    fireEvent.click(screen.getByRole('button', { name: 'Ascunde' }));
    expect(screen.getByLabelText('Parola nouă')).toHaveProperty('type', 'password');
  });

  it('keeps a weak password on the form, then signs in with the same link; a used link is expired', async () => {
    render(<ResetPassword token="fan" />);
    typePassword('password');
    save();
    expect((await screen.findByRole('alert')).textContent).toBe('Parola asta e printre cele mai folosite. Alege alta.');
    expect(screen.getByLabelText('Parola nouă')).toBeTruthy();
    expect(getState().user).toBeNull();

    typePassword(STRONG);
    expect(screen.queryByRole('alert')).toBeNull();
    save();
    await waitFor(() => expect(getState().user).toMatchObject({ role: 'fan', email_masked: 'f•••@glow.ro' }), { timeout: 3000 });

    cleanup();
    setState({ user: null });
    render(<ResetPassword token="fan" />);
    typePassword('alta-parola-buna');
    save();
    expect((await screen.findByRole('alert')).textContent).toBe('Linkul a expirat · cere altul');
  });

  it('offers a new link when the link has expired', async () => {
    render(<ResetPassword token="expired" />);
    typePassword(STRONG);
    save();
    expect((await screen.findByRole('alert')).textContent).toBe('Linkul a expirat · cere altul');
    expect(screen.queryByLabelText('Parola nouă')).toBeNull();
    expect(screen.getByRole('link', { name: 'Înapoi la intrare' }).getAttribute('href')).toBe('#/login');
    await act(async () => fireEvent.click(screen.getByRole('button', { name: 'Cere alt link' })));
    expect(screen.getByRole('heading', { name: 'Am uitat parola' })).toBeTruthy();
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'fan@glow.ro' } });
    fireEvent.click(screen.getByRole('button', { name: 'Trimite linkul' }));
    expect((await screen.findByRole('status')).textContent).toBe(LINK_SENT);
    expect(getState().user).toBeNull();
  });

  it('asks for a link when the address has no token', () => {
    render(<ResetPassword />);
    expect(screen.getByRole('heading', { name: 'Am uitat parola' })).toBeTruthy();
    expect(screen.queryByLabelText('Parola nouă')).toBeNull();
  });
});
