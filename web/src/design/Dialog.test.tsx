import { useState } from 'react';
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterAll, afterEach, beforeAll, describe, expect, it } from 'vitest';
import { Button } from './Button';
import { Dialog } from './Dialog';

function Example() {
  const [open, setOpen] = useState(false);
  return (
    <>
      <Button variant="secondary" onClick={() => setOpen(true)}>Șterge clipul</Button>
      <Dialog open={open} title="Ștergi clipul?" onClose={() => setOpen(false)} actions={<><Button variant="quiet" onClick={() => setOpen(false)}>Anulează</Button><Button>Șterge</Button></>}>
        Clipul dispare din contul tău.
      </Dialog>
    </>
  );
}

const jsdomShowModal = HTMLDialogElement.prototype.showModal;
beforeAll(() => { HTMLDialogElement.prototype.showModal = function openAsJsdomCannot(this: HTMLDialogElement) { this.open = true; }; });
afterAll(() => { HTMLDialogElement.prototype.showModal = jsdomShowModal; });
afterEach(cleanup);

function openDialog() {
  render(<Example />);
  const opener = screen.getByRole('button', { name: 'Șterge clipul' });
  opener.focus();
  fireEvent.click(opener);
  return opener;
}

describe('Dialog', () => {
  it('opens named by its title and moves focus to its first button', () => {
    openDialog();
    const dialog = screen.getByRole('dialog', { name: 'Ștergi clipul?' });
    expect(dialog.textContent).toContain('Clipul dispare din contul tău.');
    expect(document.activeElement).toBe(screen.getByRole('button', { name: 'Anulează' }));
  });

  it('closes on Escape and gives focus back to the button that opened it', () => {
    const opener = openDialog();
    fireEvent.keyDown(document.activeElement!, { key: 'Escape' });
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });

  it('closes from its own button the same way', () => {
    const opener = openDialog();
    fireEvent.click(screen.getByRole('button', { name: 'Anulează' }));
    expect(screen.queryByRole('dialog')).toBeNull();
    expect(document.activeElement).toBe(opener);
  });
});
