import { describe, expect, it } from 'vitest';
import { hashQuery, parse } from './router';
import { panelSourceLabel } from './stats';
import { returnNote, verification, type TikTokConnection } from './tiktok';

const demo: TikTokConnection = { available: true, connected: true, display_name: 'GLOW demo (simulat)', status: 'ok', demo: true };
const real: TikTokConnection = { ...demo, display_name: '@andra.cst', demo: false };
const off: TikTokConnection = { available: true, connected: false, display_name: null, status: null, demo: true };

describe('coming back from "Conectează TikTok"', () => {
  it('still opens the screen, and reads the query after the hash', () => {
    expect(parse('#/clips?tiktok=connected')).toEqual({ name: 'clips', param: undefined });
    expect(hashQuery('#/clips?tiktok=error&reason=token_exchange_failed').get('reason')).toBe('token_exchange_failed');
    expect(hashQuery('#/clips').get('tiktok')).toBeNull();
  });
  it.each([
    ['tiktok=connected', demo, { kind: 'ok', text: 'TikTok conectat ca GLOW demo (simulat) · DEMO' }],
    ['tiktok=connected', real, { kind: 'ok', text: 'TikTok conectat ca @andra.cst' }],
    ['tiktok=cancelled', off, { kind: 'info', text: 'Conectarea a fost anulată.' }],
    ['tiktok=error&reason=token_exchange_failed', off, { kind: 'error', text: 'TikTok nu a putut confirma conectarea. Încearcă din nou.' }],
    ['tiktok=error&reason=something_new', off, { kind: 'error', text: 'Conectarea la TikTok nu a reușit. Încearcă din nou.' }],
  ] as const)('?%s', (query, connection, note) => expect(returnNote(new URLSearchParams(query), connection)).toEqual(note));
  it('says nothing without ?tiktok', () => expect(returnNote(new URLSearchParams('x=1'), demo)).toBeNull());
});

describe('verification of a linked post', () => {
  it.each([
    [true, false, real, 'verificat'],
    [false, true, demo, 'verificat · DEMO, nu e o verificare reală'],
    [false, false, null, 'neverificat · conectează TikTok ca să-l verifici'],
    [false, false, off, 'neverificat · conectează TikTok ca să-l verifici'],
    [false, false, demo, 'neverificat · conectarea DEMO nu verifică postări'],
    [false, false, real, 'neverificat · nu e pe contul tău TikTok conectat'],
  ] as const)('verified=%s demo_verified=%s', (verified, demo_verified, connection, text) => expect(verification({ verified, demo_verified }, connection)).toBe(text));
});

describe('the stats panel source', () => {
  it('says TikTok · DEMO for the demo connection, else the snapshot source', () => {
    expect(panelSourceLabel({ source: 'simulated', demo_tiktok: true })).toBe('TikTok · DEMO');
    expect(panelSourceLabel({ source: 'simulated', demo_tiktok: false })).toBe('simulat');
    expect(panelSourceLabel({ source: 'tiktok', demo_tiktok: false })).toBe('TikTok');
    expect(panelSourceLabel({ source: null, demo_tiktok: false })).toBeNull();
  });
});
