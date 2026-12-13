import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { RETURN_ROUTE_KEY } from '../../shared/api';
import { resetMockState } from '../../shared/mocks/auth';
import { getState, setState } from '../../shared/store';
import { LINK_SENT } from '../../shared/passwordReset';
import { ForgotPassword } from './ForgotPassword';
import { Login } from './Login';
import { ResetPassword } from './ResetPassword';

// The screens' frame only: the 3D universe needs WebGL, which jsdom does not have.
vi.mock('../App', () => ({ useUniverse: () => null, SkinSwitch: () => null, Hud: ({ children }: { children: ReactNode }) => <section>{children}</section> }));

const STRONG = 'plaja-la-mare-2027';
const typePassword = (value: string) => fireEvent.change(screen.getByLabelText('Parola nouă'), { target: { value } });
const save = () => fireEvent.click(screen.getByRole('button', { name: 'Salvează și intră' }));
const json = (status: number, body: unknown) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
const later = () => { let answer!: (r: Response) => void; const promise = new Promise<Response>((resolve) => { answer = resolve; }); return { promise, answer }; };
/** The server as a stub instead of the mocks, to count requests and hold or fail them. */
function stubServer() {
  const server = vi.fn<typeof fetch>();
  vi.stubGlobal('fetch', server);
  vi.stubEnv('VITE_API_MOCKS', '0');
  return server;
}

beforeEach(() => {
  vi.stubEnv('VITE_API_MOCKS', '1');   // the BE-21 mocks answer, with their 300 ms latency
  sessionStorage.clear();
  resetMockState();
  location.hash = '#/login';
  setState({ user: null, authChecked: true, demo: false });
});
afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.unstubAllGlobals(); });

describe('Am uitat parola', () => {
  it('shows the one confirmation for every accepted request, whatever the email', async () => {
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
    expect(screen.getByRole('button', { name: 'Intră în cont' })).toBeTruthy();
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

describe('sending again, double submits and failures', () => {
  it('"Trimite din nou" really asks again, busy while it waits, with the same confirmation', async () => {
    const server = stubServer();
    server.mockResolvedValueOnce(json(202, { sent: true }));
    render(<ForgotPassword initialEmail="ana@gmail.com" onBack={() => {}} />);
    fireEvent.click(screen.getByRole('button', { name: 'Trimite linkul' }));
    expect((await screen.findByRole('status')).textContent).toBe(LINK_SENT);

    const second = later();
    server.mockReturnValueOnce(second.promise);
    fireEvent.click(screen.getByRole('button', { name: 'Trimite din nou' }));
    expect(screen.getByRole('button', { name: 'Se trimite…' })).toHaveProperty('disabled', true);
    await act(async () => second.answer(json(202, { sent: true })));
    expect(await screen.findByText(/^Am cerut din nou\./)).toBeTruthy();
    expect(screen.getByRole('status').textContent).toBe(LINK_SENT);
    expect(server).toHaveBeenCalledTimes(2);
    for (const [, init] of server.mock.calls) expect(init?.body).toBe(JSON.stringify({ email: 'ana@gmail.com' }));
  });

  it('"Schimbă emailul" goes back to the form with the email kept', async () => {
    stubServer().mockResolvedValue(json(202, { sent: true }));
    render(<ForgotPassword initialEmail="ana@gmail.com" onBack={() => {}} />);
    fireEvent.click(screen.getByRole('button', { name: 'Trimite linkul' }));
    await screen.findByRole('status');
    fireEvent.click(screen.getByRole('button', { name: 'Schimbă emailul' }));
    expect(screen.getByLabelText('Email')).toHaveProperty('value', 'ana@gmail.com');
  });

  it('a double submit asks for one link', async () => {
    const server = stubServer();
    const pending = later();
    server.mockReturnValue(pending.promise);
    render(<ForgotPassword initialEmail="ana@gmail.com" onBack={() => {}} />);
    const send = screen.getByRole('button', { name: 'Trimite linkul' });
    fireEvent.click(send);
    fireEvent.click(screen.getByRole('button', { name: 'Se trimite…' }));
    fireEvent.submit(screen.getByLabelText('Email').closest('form')!);
    expect(server).toHaveBeenCalledTimes(1);
    await act(async () => pending.answer(json(202, { sent: true })));
  });

  it('a double save sends one confirm', async () => {
    const server = stubServer();
    const pending = later();
    server.mockReturnValue(pending.promise);
    render(<ResetPassword token="tok" />);
    typePassword(STRONG);
    save();
    fireEvent.click(screen.getByRole('button', { name: 'Se salvează…' }));
    fireEvent.submit(screen.getByLabelText('Parola nouă').closest('form')!);
    expect(server).toHaveBeenCalledTimes(1);
    await act(async () => pending.answer(json(410, { detail: 'expired', code: 'reset_link_expired' })));
  });

  it('a network failure keeps the request form, and the fan can try again', async () => {
    const server = stubServer();
    server.mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValueOnce(json(202, { sent: true }));
    render(<ForgotPassword initialEmail="ana@gmail.com" onBack={() => {}} />);
    fireEvent.click(screen.getByRole('button', { name: 'Trimite linkul' }));
    expect((await screen.findByRole('alert')).textContent).toBe('Ceva n-a mers. Încearcă din nou.');
    expect(screen.getByLabelText('Email')).toHaveProperty('value', 'ana@gmail.com');
    fireEvent.click(screen.getByRole('button', { name: 'Trimite linkul' }));
    expect((await screen.findByRole('status')).textContent).toBe(LINK_SENT);
  });

  it('a network failure keeps the new password form, and the fan can try again', async () => {
    const server = stubServer();
    const fan = { id: 'u_9', role: 'fan', display_name: null, email_masked: 'a•••@gmail.com' };
    server.mockRejectedValueOnce(new TypeError('Failed to fetch')).mockResolvedValueOnce(json(200, { user: fan }));
    render(<ResetPassword token="tok" />);
    typePassword(STRONG);
    save();
    expect((await screen.findByRole('alert')).textContent).toBe('Ceva n-a mers. Încearcă din nou.');
    expect(screen.getByRole('button', { name: 'Salvează și intră' })).toHaveProperty('disabled', false);
    save();
    await waitFor(() => expect(getState().user).toEqual(fan), { timeout: 3000 });
  });
});

describe('after a reset', () => {
  it('a fan lands on Clipurile mele, and a route remembered before is dropped', async () => {
    sessionStorage.setItem(RETURN_ROUTE_KEY, '#/upload');
    location.hash = '#/reset/fan';
    render(<ResetPassword token="fan" />);
    typePassword(STRONG);
    save();
    await waitFor(() => expect(location.hash).toBe('#/clips'), { timeout: 3000 });
    expect(sessionStorage.getItem(RETURN_ROUTE_KEY)).toBeNull();
  });

  it('staff land on their home', async () => {
    location.hash = '#/reset/staff';
    render(<ResetPassword token="staff" />);
    typePassword('scena-mare-2027');
    save();
    await waitFor(() => expect(location.hash).toBe('#/staff/insights'), { timeout: 3000 });
    expect(getState().user?.role).toBe('staff');
  });

  it('a signed-in visitor is told whose session they are in, and the reset signs in to the link’s account', async () => {
    setState({ user: { id: 'u_other', role: 'fan', display_name: 'Ioana', email_masked: 'i•••@glow.ro' } });
    render(<ResetPassword token="fan" />);
    expect(screen.getByText('Ioana').closest('p')?.textContent).toContain('Acum ești conectat ca Ioana');
    typePassword(STRONG);
    save();
    await waitFor(() => expect(getState().user?.id).toBe('u_fan001'), { timeout: 3000 });
  });
});

describe('demo mode (the server did not answer at load)', () => {
  it('hides the form until a new check finds the server; a real reset then leaves demo mode', async () => {
    location.hash = '#/reset/fan';
    setState({ demo: true });
    render(<ResetPassword token="fan" />);
    expect(screen.queryByLabelText('Parola nouă')).toBeNull();
    expect(screen.getByRole('status').textContent).toContain('Serverul GLOW nu răspunde acum');
    fireEvent.click(screen.getByRole('button', { name: 'Încearcă din nou' }));
    expect(await screen.findByLabelText('Parola nouă')).toBeTruthy();
    expect(getState().demo).toBe(false);
    typePassword(STRONG);
    save();
    await waitFor(() => expect(getState()).toMatchObject({ user: { id: 'u_fan001' }, demo: false }), { timeout: 3000 });
  });

  it('keeps the form hidden while the server still does not answer', async () => {
    stubServer().mockRejectedValue(new TypeError('Failed to fetch'));
    setState({ demo: true });
    render(<ResetPassword token="fan" />);
    fireEvent.click(screen.getByRole('button', { name: 'Încearcă din nou' }));
    await waitFor(() => expect(screen.getByRole('button', { name: 'Încearcă din nou' })).toHaveProperty('disabled', false));
    expect(screen.queryByLabelText('Parola nouă')).toBeNull();
    expect(getState().demo).toBe(true);
  });
});

describe('back to sign-in from the reset screen', () => {
  it('carries the typed email to the sign-in form', () => {
    render(<ResetPassword />);
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'fan@glow.ro' } });
    fireEvent.click(screen.getByRole('button', { name: 'Înapoi la intrare' }));
    expect(location.hash).toBe('#/login');
    cleanup();
    render(<Login />);
    expect(screen.getByLabelText('Email')).toHaveProperty('value', 'fan@glow.ro');
  });
});
