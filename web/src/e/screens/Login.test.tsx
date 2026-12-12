import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '../../shared/api';

vi.mock('../../shared/auth', async (original) => ({ ...(await original<typeof import('../../shared/auth')>()), signUp: vi.fn(), signIn: vi.fn() }));
const { signIn, signUp } = await import('../../shared/auth');
const { Login } = await import('./Login');

afterEach(() => { cleanup(); vi.clearAllMocks(); });

async function submit(mode: 'Intră' | 'Creează cont', email: string) {
  fireEvent.click(screen.getByRole('tab', { name: mode }));
  fireEvent.change(screen.getByLabelText('Email'), { target: { value: email } });
  fireEvent.change(screen.getByLabelText('Parola'), { target: { value: 'Costinesti-2026 drop' } });
  await act(async () => { fireEvent.submit(screen.getByLabelText('Email').closest('form')!); });
}

describe('Login', () => {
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
