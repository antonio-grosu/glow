import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { crewRunToFollow, uploadCrewClip } from '../../shared/crewClips';
import { crewTimelineRequests, resetCrewClipsMock } from '../../shared/mocks/crewClips';
import { CrewVideos } from './CrewGroup';

beforeEach(() => { vi.stubEnv('VITE_API_MOCKS', '1'); vi.stubGlobal('fetch', vi.fn()); sessionStorage.setItem('glow.mockSession', 'u_fan001'); resetCrewClipsMock(); });
afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.unstubAllGlobals(); sessionStorage.clear(); });

const video = (name: string, bytes = 2048) => new File([new Uint8Array(bytes)], name, { type: 'video/mp4' });
const drop = (files: File[]) => fireEvent.drop(screen.getByText('Trageți aici videoclipurile din aceeași seară').parentElement!, { dataTransfer: { files } });
const sleep = (ms: number) => act(() => new Promise((resolve) => setTimeout(resolve, ms)));
const QUEUED = 'În coadă · pornește când se eliberează un loc';
/** With fake timers: move the clock (the mocks' latency, uploads and SYNC, and the page's polling all run on it). */
const advance = (ms: number) => act(async () => { await vi.advanceTimersByTimeAsync(ms); });
/** With fake timers: advance in small steps until `check` passes, at most `maxMs` of virtual time; no real waiting. */
async function advanceUntil(check: () => boolean, maxMs: number, stepMs = 100) {
  for (let t = 0; t < maxMs && !check(); t += stepMs) await advance(stepMs);
  expect(check()).toBe(true);
}

describe('CrewVideos', () => {
  it("shows the friends' placed videos, their overlap and the combine button", async () => {
    render(<CrewVideos crewId="g_gard01" />);
    expect(await screen.findByText('2 clipuri se suprapun 00:12–00:22', {}, { timeout: 3000 })).toBeTruthy();
    expect(screen.getAllByText('Plasat').length).toBe(2);
    expect((screen.getByRole('button', { name: 'Faceți clipul crew-ului' }) as HTMLButtonElement).disabled).toBe(false);
    expect(screen.queryByRole('button', { name: 'Șterge' })).toBeNull();
  });

  it('explains why an empty crew cannot combine', async () => {
    render(<CrewVideos crewId="g_rand01" />);
    expect(await screen.findByText('Aveți nevoie de cel puțin 2 clipuri filmate în același moment.', {}, { timeout: 3000 })).toBeTruthy();
    expect((screen.getByRole('button', { name: 'Faceți clipul crew-ului' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('refuses a file of the wrong type before uploading it, and lets the fan close the message', async () => {
    render(<CrewVideos crewId="g_rand01" />);
    await screen.findByText(/Niciun videoclip încă/, {}, { timeout: 3000 });
    drop([new File(['x'], 'poza.jpg', { type: 'image/jpeg' })]);
    expect(screen.getByRole('alert').textContent).toBe('GLOW ia .mp4, .mov, .m4v.');
    fireEvent.click(screen.getByRole('button', { name: 'Închide' }));
    expect(screen.queryByText('poza.jpg')).toBeNull();
  });

  it('uploads several videos with progress, then SYNC places them and the timeline polls until it is done', async () => {
    render(<CrewVideos crewId="g_rand01" />);
    await screen.findByText(/Niciun videoclip încă/, {}, { timeout: 3000 });
    drop([video('fan_01.mp4'), video('fan_04.mp4'), video('ceva.mp4')]);
    await waitFor(() => expect(screen.getAllByRole('progressbar').length).toBe(3), { timeout: 3000 });
    await waitFor(() => expect(screen.queryAllByRole('progressbar').length).toBe(0), { timeout: 5000 });
    expect(await screen.findByText('2 clipuri se suprapun 00:12–00:22', {}, { timeout: 9000 })).toBeTruthy();
    const unplaced = screen.getByRole('region', { name: 'Nu le-am găsit în concert' });
    expect(within(unplaced).getByText('ceva.mp4 · 00:14')).toBeTruthy();
    expect(within(screen.getByRole('list', { name: 'Videoclipuri' })).getAllByText('Andra Popescu (tu)').length).toBe(2);
    const settled = crewTimelineRequests();
    await sleep(4000);
    expect(crewTimelineRequests()).toBe(settled);
  }, 25000);

  it('sends at most 5 videos for SYNC at once and queues the rest until a place is free, without flashing the queue', async () => {
    vi.useFakeTimers();   // deterministic under load: only the virtual clock moves (FE-09)
    try {
      render(<CrewVideos crewId="g_rand01" />);
      await advanceUntil(() => !!screen.queryByText(/Niciun videoclip încă/), 2000);
      drop(['a', 'b', 'c', 'd', 'e', 'f'].map((name) => video(`${name}.mp4`)));
      // until the fresh timeline says how many places are free, no row claims to be queued
      expect(screen.getAllByText(/^[a-f]\.mp4$/).length).toBe(6);
      expect(screen.queryAllByText(QUEUED).length).toBe(0);
      await advanceUntil(() => screen.queryAllByRole('progressbar').length === 5, 2000, 50);
      expect(screen.getAllByText(QUEUED).length).toBe(1);
      await advanceUntil(() => screen.queryAllByText('Nu l-am găsit în concert').length === 6, 30000, 250);
      expect(screen.queryAllByText(QUEUED).length).toBe(0);
      expect(screen.queryByRole('alert')).toBeNull();
    } finally {
      vi.useRealTimers();
    }
  });

  it("shows a friend's new video when the page becomes visible again, without their file name", async () => {
    render(<CrewVideos crewId="g_gard01" />);
    await screen.findAllByText('Plasat', {}, { timeout: 3000 });
    sessionStorage.setItem('glow.mockSession', 'u_friend9');
    await uploadCrewClip('g_gard01', video('Bogdan Ionescu 16 ani.mp4'), () => {});
    sessionStorage.setItem('glow.mockSession', 'u_fan001');
    await act(async () => { document.dispatchEvent(new Event('visibilitychange')); });
    await waitFor(() => expect(screen.getAllByRole('listitem').length).toBe(3), { timeout: 3000 });
    expect(screen.queryByText(/Bogdan Ionescu/)).toBeNull();
  }, 15000);

  it('deletes my own video only after the confirmation', async () => {
    render(<CrewVideos crewId="g_gard01" />);
    await screen.findAllByText('Plasat', {}, { timeout: 3000 });
    drop([video('fan_06.mp4', 4096)]);
    const row = (await screen.findByText(/^fan_06\.mp4/, { selector: '.crew-clip-info span' }, { timeout: 5000 })).closest('li')!;
    fireEvent.click(within(row).getByRole('button', { name: 'Șterge' }));
    expect(screen.getByText(/^fan_06\.mp4/, { selector: '.crew-clip-info span' })).toBeTruthy();
    fireEvent.click(within(row).getByRole('button', { name: 'Da, șterge' }));
    await waitFor(() => expect(screen.queryByText(/^fan_06\.mp4/, { selector: '.crew-clip-info span' })).toBeNull(), { timeout: 3000 });
  }, 15000);

  it('shows the server refusing the same video twice, without a retry that cannot help', async () => {
    render(<CrewVideos crewId="g_gard01" />);
    await screen.findAllByText('Plasat', {}, { timeout: 3000 });
    drop([video('fan_05.mp4', 999)]);
    await waitFor(() => expect(screen.queryAllByRole('progressbar').length).toBe(0), { timeout: 5000 });
    await act(async () => { drop([video('fan_05.mp4', 999)]); });
    expect((await screen.findByRole('alert', {}, { timeout: 3000 })).textContent).toBe('Videoclipul e deja în crew.');
    expect(screen.queryByRole('button', { name: 'Reîncearcă' })).toBeNull();
    expect(screen.getByRole('button', { name: 'Închide' })).toBeTruthy();
  }, 15000);

  it('starts the crew edit and opens it in the studio, then shows it in progress and listed', async () => {
    render(<CrewVideos crewId="g_gard01" />);
    fireEvent.click(await screen.findByRole('button', { name: 'Faceți clipul crew-ului' }, { timeout: 3000 }));
    await waitFor(() => expect(location.hash).toMatch(/^#\/studio\/crew_g_gard01_[0-9a-f]+\?crew=g_gard01$/), { timeout: 3000 });
    cleanup();
    render(<CrewVideos crewId="g_gard01" />);
    const versions = await screen.findByRole('region', { name: 'Clipurile crew-ului' }, { timeout: 3000 });
    expect(within(versions).getByText('Versiunea 1 · pornită de tine')).toBeTruthy();
    expect(within(versions).getByText('În lucru')).toBeTruthy();
    expect(screen.getByRole('button', { name: 'Vezi clipul în lucru' })).toBeTruthy();
  }, 15000);

  it('offers a new version once the edit is ready, and its download', async () => {
    await crewRunToFollow('g_gard01');
    render(<CrewVideos crewId="g_gard01" />);
    const again = await screen.findByRole('button', { name: 'Faceți din nou' }, { timeout: 12000 });
    expect((again as HTMLButtonElement).disabled).toBe(false);
    const versions = screen.getByRole('region', { name: 'Clipurile crew-ului' });
    expect(within(versions).getByText('Gata')).toBeTruthy();
    expect(within(versions).getByRole('link', { name: 'Descarcă' }).getAttribute('href')).toBe('/media/glow_fan_01.mp4');
    fireEvent.click(within(versions).getByRole('button', { name: 'Vezi' }));
    expect(location.hash).toMatch(/^#\/result\/crew_g_gard01_[0-9a-f]+\?crew=g_gard01$/);
  }, 20000);
});
