import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it } from 'vitest';
import { BackupNotice } from './BackupNotice';

afterEach(cleanup);

it('always labels backup playback, including real footage', () => {
  render(<BackupNotice />);
  expect(screen.getByRole('status').textContent).toBe('înregistrare de rezervă');
});

it('also labels synthetic footage and explains why the backup is playing', () => {
  render(<BackupNotice simulated reason="backend indisponibil" />);
  expect(screen.getByRole('status').textContent).toContain('înregistrare de rezervă');
  expect(screen.getByRole('status').textContent).toContain('imagini simulate');
  expect(screen.getByRole('status').textContent).toContain('backend indisponibil');
});
