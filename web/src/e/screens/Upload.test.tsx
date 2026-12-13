import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';

vi.mock('../App', () => ({ useUniverse: () => null, Hud: ({ children }: { children: ReactNode }) => <div>{children}</div> }));
vi.mock('../../shared/backend', async (original) => ({
  ...(await original<typeof import('../../shared/backend')>()),
  isBackendReady: vi.fn(),
  startRun: vi.fn(),
}));
const { isBackendReady, startRun } = await import('../../shared/backend');
const { Upload } = await import('./Upload');

afterEach(() => { cleanup(); vi.unstubAllGlobals(); vi.clearAllMocks(); });

describe('Upload', () => {
  it('uploads nothing when the fan leaves during the /health check', async () => {
    let ready = (_ok: boolean) => {};
    vi.mocked(isBackendReady).mockReturnValue(new Promise((resolve) => { ready = resolve; }));
    vi.stubGlobal('fetch', vi.fn<typeof fetch>(() => Promise.reject(new TypeError('offline'))));   // /api/festivals: the fallback list
    Object.assign(URL, { createObjectURL: () => 'blob:clip', revokeObjectURL: () => {} });   // jsdom has no blob URLs
    const { container, unmount } = render(<Upload />);

    const clip = new File(['video'], 'set.mov', { type: 'video/quicktime', lastModified: Date.parse('2026-07-10T20:00:00Z') });
    fireEvent.change(container.querySelector('input[type=file]')!, { target: { files: [clip] } });
    fireEvent.click(screen.getByRole('button', { name: 'GLOW it' }));
    unmount();
    await act(async () => { ready(true); });

    expect(isBackendReady).toHaveBeenCalledTimes(1);
    expect(startRun).not.toHaveBeenCalled();
  });
});
