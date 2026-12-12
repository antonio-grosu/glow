import { act, cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { CrewVideos } from './CrewGroup';

beforeEach(() => { vi.stubEnv('VITE_API_MOCKS', '1'); vi.stubGlobal('fetch', vi.fn()); sessionStorage.setItem('glow.mockSession', 'u_fan001'); });
afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.unstubAllGlobals(); sessionStorage.clear(); });

const video = (name: string, bytes = 2048) => new File([new Uint8Array(bytes)], name, { type: 'video/mp4' });
const drop = (files: File[]) => fireEvent.drop(screen.getByText('Aruncă aici videoclipurile din seara asta').parentElement!, { dataTransfer: { files } });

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
    expect(await screen.findByText('Adăugați cel puțin 2 videoclipuri filmate în același moment.', {}, { timeout: 3000 })).toBeTruthy();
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
    expect(screen.getAllByRole('progressbar').length).toBe(3);
    await waitFor(() => expect(screen.queryAllByRole('progressbar').length).toBe(0), { timeout: 5000 });
    expect(await screen.findByText('2 clipuri se suprapun 00:12–00:22', {}, { timeout: 9000 })).toBeTruthy();
    expect(screen.getByText('Nu l-am găsit în concert')).toBeTruthy();
    expect(screen.getAllByText('Andra Popescu (tu)').length).toBe(3);
  }, 20000);

  it('deletes my own video only after the confirmation', async () => {
    render(<CrewVideos crewId="g_gard01" />);
    await screen.findAllByText('Plasat', {}, { timeout: 3000 });
    drop([video('fan_06.mp4', 4096)]);
    const row = (await screen.findByText('fan_06.mp4', { selector: '.crew-clip-info span' }, { timeout: 5000 })).closest('li')!;
    fireEvent.click(within(row).getByRole('button', { name: 'Șterge' }));
    fireEvent.click(within(row).getByRole('button', { name: 'Da, șterge' }));
    await waitFor(() => expect(screen.queryByText('fan_06.mp4', { selector: '.crew-clip-info span' })).toBeNull(), { timeout: 3000 });
  }, 15000);

  it('shows the server refusing the same video twice, with a retry', async () => {
    render(<CrewVideos crewId="g_gard01" />);
    await screen.findAllByText('Plasat', {}, { timeout: 3000 });
    drop([video('fan_05.mp4', 999)]);
    await waitFor(() => expect(screen.queryAllByRole('progressbar').length).toBe(0), { timeout: 5000 });
    await act(async () => { drop([video('fan_05.mp4', 999)]); });
    expect((await screen.findByRole('alert', {}, { timeout: 3000 })).textContent).toBe('Videoclipul e deja în crew.');
    expect(screen.getByRole('button', { name: 'Reîncearcă' })).toBeTruthy();
  }, 15000);
});
