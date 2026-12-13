import { cleanup, renderHook, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { loadJson, useClipData } from './media';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('allows a failed asset request to be retried', async () => {
  const fetch = vi.spyOn(globalThis, 'fetch').mockResolvedValueOnce(new Response(null, { status: 404 })).mockResolvedValueOnce(Response.json({ ready: true }));
  await expect(loadJson('/media/retry.json')).rejects.toThrow('Fișierele demonstrației');
  await expect(loadJson('/media/retry.json')).resolves.toEqual({ ready: true });
  expect(fetch).toHaveBeenCalledTimes(2);
});

it('reports missing placeholder assets without an unhandled rejection', async () => {
  vi.spyOn(globalThis, 'fetch').mockRejectedValue(new TypeError('offline'));
  const { result } = renderHook(() => useClipData('fan_missing'));
  await waitFor(() => expect(result.current).toEqual({ error: 'Fișierele demonstrației nu sunt disponibile.' }));
});

it('does not request placeholder assets for live runs', () => {
  const fetch = vi.spyOn(globalThis, 'fetch');
  const { result } = renderHook(() => useClipData(null));
  expect(result.current).toBeNull();
  expect(fetch).not.toHaveBeenCalled();
});
