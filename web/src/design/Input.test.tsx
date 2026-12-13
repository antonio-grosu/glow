import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it } from 'vitest';
import { Input } from './Input';

afterEach(cleanup);

describe('Input', () => {
  it('is named by its label and described by its hint', () => {
    render(<Input label="Parola" type="password" hint="Cel puțin 8 caractere." />);
    const input = screen.getByLabelText('Parola');
    expect(input.getAttribute('aria-invalid')).toBeNull();
    expect(document.getElementById(input.getAttribute('aria-describedby')!)!.textContent).toBe('Cel puțin 8 caractere.');
  });

  it('marks itself invalid and describes the error after the hint', () => {
    render(<Input label="Link TikTok" hint="Din aplicația TikTok." error="Acesta nu e un link TikTok." />);
    const input = screen.getByLabelText('Link TikTok');
    expect(input.getAttribute('aria-invalid')).toBe('true');
    const descriptions = input.getAttribute('aria-describedby')!.split(' ').map((id) => document.getElementById(id)!.textContent);
    expect(descriptions).toEqual(['Din aplicația TikTok.', 'Acesta nu e un link TikTok.']);
  });
});
