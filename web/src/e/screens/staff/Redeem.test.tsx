import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { Redeem } from './Redeem';

beforeEach(() => { vi.stubEnv('VITE_API_MOCKS', '1'); vi.stubGlobal('fetch', vi.fn()); sessionStorage.setItem('glow.mockSession', 'u_staff01'); });
afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.unstubAllGlobals(); sessionStorage.clear(); });

async function check(code: string) {
  fireEvent.change(screen.getByLabelText('Codul fanului'), { target: { value: code } });
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Verifică' })); await new Promise((r) => setTimeout(r, 400)); });
}
const card = () => document.querySelector('.redeem-result')!.textContent;

describe('Redeem', () => {
  it('checks a valid code, redeems it after a confirmation, and then shows it used', async () => {
    render(<Redeem />);
    await check('k7q2-9mzd');
    expect(card()).toContain('Reducere de 20% la merch');
    expect(card()).toContain('Cod valid');
    fireEvent.click(screen.getByRole('button', { name: 'Folosește' }));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Da, folosește' })); await new Promise((r) => setTimeout(r, 400)); });
    expect(card()).toMatch(/Folosit deja la .* de Ana/);
    await check('K7Q29MZD');
    expect(card()).toMatch(/Folosit deja la .* de Ana/);
    expect(screen.queryByRole('button', { name: 'Folosește' })).toBeNull();
  });

  it('says DEMO, used and invalid, without a "Folosește" for them', async () => {
    render(<Redeem />);
    await check('Q7MZ-K29D');
    expect(card()).toContain('Cod DEMO · nu se acordă');
    await check('XN4P8W2R');
    expect(card()).toContain('Folosit deja la 10 iul., 22:05 de Mihai');
    await check('ABCD-EFGH');
    expect(card()).toBe('Cod invalid');
    await check('nu e cod');
    expect(card()).toBe('Cod invalid');
    expect(screen.queryByRole('button', { name: 'Folosește' })).toBeNull();
  });
});
