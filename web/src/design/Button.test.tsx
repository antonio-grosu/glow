import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { Button } from './Button';

afterEach(cleanup);

describe('Button', () => {
  it('renders each variant, primary by default, as a plain button that does not submit forms', () => {
    render(<><Button>GLOW it</Button><Button variant="secondary">Alt clip</Button><Button variant="quiet">Anulează</Button></>);
    expect(screen.getByRole('button', { name: 'GLOW it' }).className).toBe('ds-button ds-button--primary');
    expect(screen.getByRole('button', { name: 'Alt clip' }).className).toBe('ds-button ds-button--secondary');
    expect(screen.getByRole('button', { name: 'Anulează' }).className).toBe('ds-button ds-button--quiet');
    expect(screen.getByRole('button', { name: 'GLOW it' }).getAttribute('type')).toBe('button');
  });

  it('passes its props through: submit type, disabled, click', () => {
    const onClick = vi.fn();
    render(<><Button type="submit" className="wide">Intră</Button><Button disabled onClick={onClick}>Se încarcă</Button></>);
    expect(screen.getByRole('button', { name: 'Intră' }).getAttribute('type')).toBe('submit');
    expect(screen.getByRole('button', { name: 'Intră' }).className).toBe('ds-button ds-button--primary wide');
    fireEvent.click(screen.getByRole('button', { name: 'Se încarcă' }));
    expect(onClick).not.toHaveBeenCalled();
  });
});
