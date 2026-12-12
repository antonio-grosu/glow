import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../shared/api';

const TERMS = { version: '2026-12-12', title: 'Termenii și condițiile GLOW', summary: 'Orice clip făcut de GLOW poate fi folosit de festival', text_md: 'Text.', draft: true };
vi.mock('../../shared/auth', async (original) => ({ ...(await original<typeof import('../../shared/auth')>()), signUp: vi.fn(), signIn: vi.fn() }));
const { signIn, signUp } = await import('../../shared/auth');
const { Login } = await import('./Login');

// sign-up needs the current terms ticked (FE-16): GET /api/terms answers one version
beforeEach(() => vi.stubGlobal('fetch', vi.fn(async () => new Response(JSON.stringify(TERMS), { status: 200, headers: { 'Content-Type': 'application/json' } }))));
afterEach(() => { cleanup(); vi.clearAllMocks(); vi.unstubAllGlobals(); });

async function fill(mode: 'Intră' | 'Creează cont', email: string) {
  await act(async () => { fireEvent.click(screen.getByRole('tab', { name: mode })); });   // sign-up loads the terms
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } });
  fireEvent.change(screen.getByLabelText('Parola'), { target: { value: 'Costinesti-2026 drop' } });
}

async function submit(mode: 'Intră' | 'Creează cont', email: string) {
  await fill(mode, email);
  if (mode === 'Creează cont') fireEvent.click(await screen.findByRole('checkbox', { name: 'Accept termenii' }));
  await act(async () => { fireEvent.submit(screen.getByLabelText('Email').closest('form')!); });
}

describe('Login', () => {
  it('signs up only once the fan accepts the current terms, and sends their version', async () => {
    vi.mocked(signUp).mockRejectedValue(new ApiError(409, 'email_taken', 'taken'));
    render(<Login />);
    await fill('Creează cont', 'ana@gmail.com');
    const box = await screen.findByRole('checkbox', { name: 'Accept termenii' });
    expect(document.getElementById(box.getAttribute('aria-describedby')!.split(' ')[0])!.textContent).toContain(TERMS.summary);
    expect((screen.getByRole('button', { name: 'Creează cont' }) as HTMLButtonElement).disabled).toBe(true);
    fireEvent.click(box);
    await act(async () => { fireEvent.submit(screen.getByLabelText('Email').closest('form')!); });
    expect(signUp).toHaveBeenCalledWith('ana@gmail.com', 'Costinesti-2026 drop', '', '2026-12-12');
  });

  it('shows the wait when sign-ups from this place are rate-limited (429), for any email', async () => {
    vi.mocked(signUp).mockRejectedValue(new ApiError(429, 'too_many_attempts', 'too many attempts', { retry_after_s: 120 }));
    render(<Login />);
    await submit('Creează cont', 'ana@gmail.com');
    expect(screen.getByRole('alert').textContent).toBe('Prea multe încercări · încearcă peste 2 min');
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'bogdan@gmail.com' } });
    expect(screen.getByRole('alert').textContent).toBe('Prea multe încercări · încearcă peste 2 min');
  });

  it('keeps a sign-in lock to its email, and does not carry it into sign-up', async () => {
    vi.mocked(signIn).mockRejectedValue(new ApiError(429, 'too_many_attempts', 'too many attempts', { retry_after_s: 300 }));
    render(<Login />);
    await submit('Intră', 'ana@gmail.com');
    expect(screen.getByRole('alert').textContent).toBe('Prea multe încercări · încearcă peste 5 min');
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'bogdan@gmail.com' } });
    expect(screen.queryByRole('alert')).toBeNull();
    fireEvent.click(screen.getByRole('tab', { name: 'Creează cont' }));
    fireEvent.change(screen.getByLabelText('Email'), { target: { value: 'ana@gmail.com' } });
    expect(screen.queryByRole('alert')).toBeNull();
  });
});
