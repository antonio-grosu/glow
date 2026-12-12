import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PostLink } from './PostLink';

const CLIP = 'fan_02_20261212-185600_6a7b8c';
const VIDEO = 'https://www.tiktok.com/@andra.cst/video/7312345678901234567';
const fetchMock = vi.fn<typeof fetch>();
const onPost = vi.fn();

beforeEach(() => {
  vi.stubEnv('VITE_API_MOCKS', '1');
  vi.stubGlobal('fetch', fetchMock);
});
afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.unstubAllGlobals(); fetchMock.mockReset(); onPost.mockReset(); });

async function paste(text: string) {
  fireEvent.change(await screen.findByLabelText('Ai postat clipul? Lipește linkul'), { target: { value: text } });
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Leagă' })); });
}

describe('PostLink', { timeout: 20000 }, () => {
  it('links a post, shows its card, and unlinks it after a confirmation', async () => {
    render(<PostLink clipId={CLIP} onPost={onPost} />);
    await paste(`Uite clipul: ${VIDEO}`);
    expect(await screen.findByText('@andra.cst', {}, { timeout: 10000 })).toBeTruthy();
    expect(screen.getByText('neverificat')).toBeTruthy();
    expect(screen.getByRole('link', { name: 'Deschide pe TikTok' }).getAttribute('href')).toBe(VIDEO);
    fireEvent.click(screen.getByRole('button', { name: 'Dezleagă' }));
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Da, dezleagă' })); });
    expect(await screen.findByLabelText('Ai postat clipul? Lipește linkul', {}, { timeout: 10000 })).toBeTruthy();
    expect(onPost.mock.calls.map(([post]) => post?.url ?? null)).toEqual([null, VIDEO, null]);
  });

  it('refuses a text without a TikTok video link and sends nothing', async () => {
    render(<PostLink clipId={CLIP} onPost={onPost} />);
    await paste('https://www.instagram.com/reel/C1a2b3c4d5/');
    expect(screen.getByRole('alert').textContent).toBe('Nu e un link de video TikTok.');
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it.each([
    ['7000000000000000404', 'TikTok nu găsește video-ul. E public?', false],
    ['7000000000000000504', 'TikTok nu răspunde, încearcă din nou.', true],
  ])('shows the copy for video %s, with a retry only when TikTok did not answer', async (id, copy, retry) => {
    render(<PostLink clipId={CLIP} onPost={onPost} />);
    await paste(`https://www.tiktok.com/@ana/video/${id}`);
    await waitFor(() => expect(screen.getByRole('alert').textContent).toContain(copy), { timeout: 10000 });
    expect(screen.queryByRole('button', { name: 'Încearcă din nou' }) !== null).toBe(retry);
  });

  it('shows our poster when TikTok\'s thumbnail does not load', async () => {
    render(<PostLink clipId={CLIP} onPost={onPost} />);
    await paste(VIDEO);
    const image = await screen.findByAltText('Cadru din postarea TikTok', {}, { timeout: 10000 });
    expect(image.getAttribute('src')).toBe('https://p16-sign.tiktokcdn.com/mock/7312345678901234567.jpeg');
    fireEvent.error(image);
    expect(screen.getByAltText('Cadru din postarea TikTok').getAttribute('src')).toBe('/media/fan_02.jpg');
  });
});
