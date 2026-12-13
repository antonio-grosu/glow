import { afterEach, describe, expect, it, vi } from 'vitest';
import { loadBackup } from './backups';

const sync = { status: 'ok', confidence: 0.81, artist: 'Artist', song: 'Song', section: 'chorus', set_time: '00:12.500' };
const sent = { duration: 10, step: 0.5, bins: [], peaks: [], mix_plan: [{ start: 1, end: 2, near_gain_db: -8, reason: 'speech' }] };
const hook = { hook: {}, moment: { t: 3, kind: 'singing', strength: 0.7 }, caption: { text: 'Refrenul' } };
const edl = { output: { width: 1080, height: 1920, fps: 30 }, sources: { fan: { master_offset_s: 2 } }, segments: [{ source: 'fan', in_s: 1, out_s: 5, speed: 1, reason: 'peak', audio: {} }], overlays: [], metrics: { fan_pov_ratio: 1, duration_s: 4, cuts: 0 } };
const files = ['sync.json', 'sent.json', 'hook.json', 'edit.edl.json'];
const entry = (step: string) => ({ file: `demo/backup_${step}.mp4`, labelled: { file: `demo/backup_${step}.labelled.mp4` } as { file: string } | undefined, simulated: true, verify: { ok: true, checks: [{ ok: true }] }, replay: { dir: `demo/replay/${step}`, files } });
const manifest = () => ({ backups: { solo: entry('solo'), crew: entry('crew'), choir: entry('choir') } });

function serve(value: unknown = manifest()) {
  return vi.spyOn(globalThis, 'fetch').mockImplementation(async (url, init) => {
    if (init?.method === 'HEAD') return new Response(null, { headers: { 'content-type': 'video/mp4' } });
    if (url === '/demo/backups.json') return Response.json(value);
    const name = String(url).split('/').pop();
    const data = { 'sync.json': sync, 'sent.json': sent, 'hook.json': hook, 'edit.edl.json': edl }[name ?? ''];
    return data ? Response.json(data) : new Response(null, { status: 404 });
  });
}

afterEach(() => vi.restoreAllMocks());

describe('checked demo backups', () => {
  it.each(['solo', 'crew', 'choir'] as const)('loads the %s backup and its measured agent results', async (step) => {
    serve();
    const backup = await loadBackup(step);
    expect(backup?.video).toBe(`/demo/backup_${step}.labelled.mp4`);   // the copy with the burned-in backup badge
    expect(backup?.simulated).toBe(true);
    expect(backup?.input.sync).toMatchObject({ confidence: 0.81, section: 'refren' });
    expect(backup?.input.sent?.mix_plan[0]).toMatchObject({ ambient_gain_db: -8 });
    expect(backup?.input.hook).toMatchObject({ kind: 'singing', from: 3 });
    expect(backup?.input.edl?.segments[0]).toMatchObject({ at_s: 0, master_in: 3 });
  });
  it('does not substitute another kind of backup', async () => {
    serve({ backups: { solo: entry('solo') } });
    expect(await loadBackup('crew')).toBeNull();
  });
  it.each(['unchecked', 'failed', 'missing-json', 'outside-demo', 'no-labelled-copy'])('refuses %s assets', async (kind) => {
    const value = manifest();
    if (kind === 'unchecked') value.backups.solo.verify.checks = [];
    if (kind === 'failed') value.backups.solo.verify.checks[0].ok = false;
    if (kind === 'missing-json') value.backups.solo.replay.files = [];
    if (kind === 'outside-demo') value.backups.solo.labelled = { file: 'demo/../private.mp4' };
    if (kind === 'no-labelled-copy') value.backups.solo.labelled = undefined;   // never play the unlabelled checked file
    serve(value);
    expect(await loadBackup('solo')).toBeNull();
  });
  it('keeps real footage distinct from synthetic footage', async () => {
    const value = manifest(); value.backups.solo.simulated = false; serve(value);
    expect((await loadBackup('solo'))?.simulated).toBe(false);
  });
  it('falls back when the manifest is absent or unreadable', async () => {
    const fetch = vi.spyOn(globalThis, 'fetch').mockResolvedValue(new Response(null, { status: 404 }));
    expect(await loadBackup('solo')).toBeNull();
    fetch.mockResolvedValue(new Response('<html>'));
    expect(await loadBackup('solo')).toBeNull();
    fetch.mockRejectedValue(new TypeError('offline'));
    expect(await loadBackup('solo')).toBeNull();
  });
  it('refuses a missing video even when the JSON exists', async () => {
    const fetch = serve();
    const normal = fetch.getMockImplementation()!;
    fetch.mockImplementation((url, init) => init?.method === 'HEAD' ? Promise.resolve(new Response(null, { status: 404 })) : normal(url, init));
    expect(await loadBackup('solo')).toBeNull();
  });
});
