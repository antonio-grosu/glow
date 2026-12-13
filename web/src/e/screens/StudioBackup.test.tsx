import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import type { ComponentProps, ReactNode } from 'react';
import { useGlowRun, type GlowRun } from '../../shared/backend';
import { fetchChoirRuns, type ChoirRun } from '../../shared/choir';
import { mockChoirInput } from '../../shared/mocks/choir';
import type { RunInput } from '../../shared/pipeline';
import { Studio } from './Studio';
import { canOpen } from '../../shared/auth';
import { parse } from '../../shared/router';

const { coreRender, universe, core } = vi.hoisted(() => ({
  coreRender: vi.fn(),
  universe: { resume: vi.fn(), pause: vi.fn(), setShot: vi.fn(), setLabelMode: vi.fn(), pulse: vi.fn() },
  core: { resume: vi.fn(), pause: vi.fn(), setLayout: vi.fn(), enter: vi.fn(), setLabelsVisible: vi.fn() },
}));
vi.mock('../App', () => ({ useUniverse: () => universe, useCore: () => core, Hud: ({ children }: { children: ReactNode }) => <section>{children}</section> }));
vi.mock('../../shared/backend', () => ({ useGlowRun: vi.fn() }));
vi.mock('../../shared/choir', async (original) => ({ ...await original<typeof import('../../shared/choir')>(), fetchChoirRuns: vi.fn() }));
vi.mock('../../shared/mocks/choir', async (original) => ({ ...await original<typeof import('../../shared/mocks/choir')>(), mockChoirInput: vi.fn() }));
vi.mock('../BeforeAfter', () => ({ BeforeAfter: ({ afterSrc }: { afterSrc: string }) => <video aria-label="Clipul redat" src={afterSrc} /> }));
vi.mock('../core/CoreStudio', () => ({
  CoreStudio: (props: ComponentProps<typeof import('../core/CoreStudio').CoreStudio>) => {
    coreRender(props);
    return <><p role="status">{props.queued ? 'În așteptare' : 'Redare disponibilă'}</p><button onClick={props.onDone}>Termină redarea</button></>;
  },
}));

function inputWithPhones(count: number, prefix: string): RunInput {
  return {
    sync: null, sent: null, hook: null,
    edl: {
      output: { width: 1080, height: 1920, fps: 30 },
      segments: Array.from({ length: count }, (_, i) => ({ source: `fan:${prefix}_${i}.mp4`, in_s: 0, out_s: 1, speed: 1, at_s: i, master_in: i, reason: 'chorus', audio: {} })),
      overlays: [], metrics: { fan_pov_ratio: 1, duration_s: count, cuts: count - 1 },
    },
  };
}
const recordedInput = inputWithPhones(3, 'recorded');
const mockInput = inputWithPhones(5, 'mock');
const recorded: GlowRun = {
  mode: 'backup', backupSimulated: true, simulatedWhy: 'backend indisponibil', input: recordedInput,
  finished: true, afterSrc: '/demo/backup_choir.mp4', downloadSrc: '/demo/backup_choir.mp4', runId: null,
  error: null, errorCode: null, errorDetail: null, canRetry: false,
};
const original: ChoirRun = {
  id: 'choir_original', kind: 'choir', original_name: 'phone.mp4', festival: 'beachplease',
  event: { id: 'ev_1', name: 'Festival', stage: 'Stage', night: 'Noaptea 1' }, recorded_at: null,
  status: 'finished', ok: true, error: null, created_at: '2026-12-13T00:00:00Z', finished_at: '2026-12-13T00:01:00Z',
  duration_s: 5, sync: null, caption: null, poster_url: null, before_url: '/media/fan_04.mp4', after_url: '/media/original-choir.mp4', download_url: '/media/original-choir.mp4', posts: [],
  part: { section: 'chorus', from_s: 14, to_s: 20, artist: 'Artist', song: 'Song' },
  credits: Array.from({ length: 5 }, (_, i) => ({ fan_label: `Fan #original-${i}`, tiktok: null, seconds_on_screen: 1 })),
};
const callbacks = { onResult: vi.fn(), onCore: vi.fn() };

beforeEach(() => {
  vi.stubEnv('VITE_API_MOCKS', '1');
  location.hash = '#/result/choir_original?choir=ev_1';
  vi.mocked(useGlowRun).mockReturnValue(recorded);
  vi.mocked(fetchChoirRuns).mockResolvedValue([original]);
  vi.mocked(mockChoirInput).mockReturnValue(mockInput);
});
afterEach(() => {
  cleanup();
  vi.clearAllMocks();
  vi.unstubAllEnvs();
  vi.useRealTimers();
  location.hash = '';
});

describe('CHOIR when the studio falls back to a recorded backup', () => {
  it('keeps the recorded phones, video and download with mocks enabled, without crediting the original run', async () => {
    render(<Studio clipId="choir_original" startInResult {...callbacks} />);
    await screen.findByText('CHOIR · 3 telefoane');
    expect(screen.getByLabelText('Clipul redat').getAttribute('src')).toBe(recorded.afterSrc);
    expect(screen.getByRole('link', { name: 'Salvează' }).getAttribute('href')).toBe(recorded.downloadSrc);
    expect(screen.queryByText('Fan #original-0')).toBeNull();
    expect(screen.queryByText('CHOIR · 5 telefoane')).toBeNull();
    expect(screen.getByText('înregistrare de rezervă', { exact: false })).toBeTruthy();
  });

  it('opens the CHOIR backup after its staff run list cannot load, retaining an authorized route', async () => {
    vi.mocked(fetchChoirRuns).mockRejectedValue(new TypeError('backend offline'));
    render(<Studio clipId="choir_original" startInResult {...callbacks} />);
    const openBackup = await screen.findByRole('button', { name: 'Deschide demonstrația de rezervă' });
    expect(useGlowRun).not.toHaveBeenCalled();
    fireEvent.click(openBackup);
    await screen.findByText('CHOIR · 3 telefoane');
    await waitFor(() => expect(useGlowRun).toHaveBeenCalledWith(expect.objectContaining({ kind: 'choir', follow: null, live: false })));
    expect(screen.getByRole('link', { name: 'Salvează' }).getAttribute('href')).toBe(recorded.downloadSrc);
    expect(screen.queryByText('Fan #original-0')).toBeNull();
    expect(location.hash).toBe('#/result/choir_original?choir=ev_1');
    expect(canOpen('staff', parse(location.hash))).toBe(true);
  });

  it('does not pause backup playback behind the original run’s queue', async () => {
    vi.useFakeTimers();
    vi.mocked(fetchChoirRuns).mockResolvedValue([{ ...original, status: 'queued', ok: null, credits: [] }]);
    location.hash = '#/studio/choir_original?choir=ev_1';
    render(<Studio clipId="choir_original" startInResult={false} {...callbacks} />);
    await act(async () => { await Promise.resolve(); });
    await act(async () => { await vi.advanceTimersByTimeAsync(2000); });
    expect(screen.getByRole('status').textContent).toBe('Redare disponibilă');
    const props = coreRender.mock.calls.at(-1)?.[0];
    expect(props.queued).toBe(false);
    expect(props.glowRun.input).toBe(recordedInput);
    expect(props.script.results.choir.phones).toEqual(['fan:recorded_0.mp4', 'fan:recorded_1.mp4', 'fan:recorded_2.mp4']);
  });
});

describe('CHOIR result of a live run', () => {
  it('counts the phones in the edit, not the credits (one per fan: a fan may film two of the phones)', async () => {
    vi.unstubAllEnvs();   // a real run, no mocks
    const live: GlowRun = { ...recorded, mode: 'live', backupSimulated: undefined, simulatedWhy: null, input: inputWithPhones(4, 'phone'), runId: 'choir_original', afterSrc: '/api/runs/choir_original/files/final.mp4', downloadSrc: '/api/clips/choir_original/download' };
    vi.mocked(useGlowRun).mockReturnValue(live);
    vi.mocked(fetchChoirRuns).mockResolvedValue([{ ...original, credits: original.credits.slice(0, 3) }]);
    render(<Studio clipId="choir_original" startInResult {...callbacks} />);
    await screen.findByText('CHOIR · 4 telefoane');
    expect(screen.queryByText('CHOIR · 3 telefoane')).toBeNull();
    expect(screen.getByText('4 telefoane, același moment')).toBeTruthy();
  });
});
