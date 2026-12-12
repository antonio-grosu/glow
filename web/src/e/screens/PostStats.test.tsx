import { act, cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { findMockClip } from '../../shared/mocks/clips';
import type { Post } from '../../shared/posts';
import { PostStats } from './PostStats';

const CLIP = 'fan_02_20261212-185600_6a7b8c';
const post = (videoId: string): Post => ({
  id: `p_${videoId}`, clip_id: CLIP, origin: 'glow', festival: 'beachplease', platform: 'tiktok', url: `https://www.tiktok.com/@ana/video/${videoId}`, video_id: videoId, author_name: 'ana', title: null,
  thumbnail_url: null, verified: false, demo_verified: false, checked: true, status: 'active', linked_at: new Date().toISOString(),
});
const linked = (videoId: string) => { const p = post(videoId); findMockClip(CLIP)!.posts.splice(0, Infinity, p); return p; };
const onLatest = vi.fn();

beforeEach(() => { vi.stubEnv('VITE_API_MOCKS', '1'); vi.stubGlobal('fetch', vi.fn()); });
afterEach(() => { cleanup(); vi.unstubAllEnvs(); vi.unstubAllGlobals(); onLatest.mockReset(); findMockClip(CLIP)!.posts.splice(0, Infinity); });

describe('PostStats', () => {
  it('shows the four numbers, each labelled simulat, the trend and when it was updated', async () => {
    render(<PostStats clipId={CLIP} post={linked('7312345678901234123')} onLatest={onLatest} />);
    expect(await screen.findByText('vizualizări', {}, { timeout: 3000 })).toBeTruthy();
    expect(screen.getAllByText('simulat').length).toBe(5);
    expect(screen.getByRole('img', { name: /Vizualizările în timp, din 12 măsurători/ })).toBeTruthy();
    expect(screen.getByText('actualizat chiar acum')).toBeTruthy();
    await waitFor(() => expect(onLatest).toHaveBeenLastCalledWith(expect.objectContaining({ source: 'simulated' })));
  });

  it('labels TikTok numbers TikTok, with no simulat', async () => {
    render(<PostStats clipId={CLIP} post={linked('7312345678901234777')} onLatest={onLatest} />);
    expect(await screen.findByText('TikTok', {}, { timeout: 3000 })).toBeTruthy();
    expect(screen.queryByText('simulat')).toBeNull();
  });

  it('refreshes once, then counts down to the next refresh', async () => {
    render(<PostStats clipId={CLIP} post={linked('7312345678901234123')} onLatest={onLatest} />);
    const button = await screen.findByRole('button', { name: 'Reîmprospătează' }, { timeout: 3000 });
    await act(async () => { fireEvent.click(button); await new Promise((r) => setTimeout(r, 700)); });
    await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Reîmprospătează' })); await new Promise((r) => setTimeout(r, 700)); });
    expect(screen.getByRole('status').textContent).toMatch(/^Poți reîmprospăta peste (59|60) s$/);
    expect((screen.getByRole('button', { name: 'Reîmprospătează' }) as HTMLButtonElement).disabled).toBe(true);
  });

  it('keeps the last numbers and says when they could not be updated', async () => {
    render(<PostStats clipId={CLIP} post={linked('7312345678901234500')} onLatest={onLatest} />);
    expect(await screen.findByText(/nu s-au putut actualiza ·/, {}, { timeout: 3000 })).toBeTruthy();
    expect(screen.getByText('vizualizări')).toBeTruthy();
  });

  it('says the post no longer exists and stops refreshing', async () => {
    const gone = linked('7312345678901234410');
    gone.status = 'gone';
    render(<PostStats clipId={CLIP} post={gone} onLatest={onLatest} />);
    expect(await screen.findByText(/Postarea nu mai există/, {}, { timeout: 3000 })).toBeTruthy();
    expect(screen.queryByRole('button', { name: 'Reîmprospătează' })).toBeNull();
  });
});
