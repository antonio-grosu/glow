import type { RunInput } from './pipeline';
import { toSyncInfo, toSentData, toHookInfo, toUiEdl, type BackendSync, type BackendSent, type BackendHook, type BackendEdl } from './runData';

export type BackupStep = 'solo' | 'crew' | 'choir';
export interface Backup { video: string; input: RunInput; simulated: boolean }
interface BackupEntry {
  file: string;
  /** BE-28's presentation copy with the burned-in "ÎNREGISTRARE DE REZERVĂ" badge: the only file the app may play or offer (docs/demo-runbook.md). */
  labelled?: { file: string };
  simulated: boolean;
  verify: { ok: boolean; checks: { ok: boolean }[] };
  replay: { dir: string; files: string[] };
}

function demoUrl(path: string): string {
  if (!/^demo\/[a-zA-Z0-9_./-]+$/.test(path) || path.split('/').includes('..')) throw new Error('Cale de rezervă invalidă');
  return `/${path}`;
}

async function read<T>(url: string, signal: AbortSignal): Promise<T> {
  const response = await fetch(url, { signal });
  if (!response.ok) throw new Error(`Înregistrare indisponibilă: ${response.status}`);
  return response.json();
}

export async function loadBackup(step: BackupStep): Promise<Backup | null> {
  try {
    const signal = AbortSignal.timeout(5000);
    const manifest = await read<{ backups: Partial<Record<BackupStep, BackupEntry>> }>('/demo/backups.json', signal);
    const entry = manifest.backups?.[step];
    if (!entry || entry.verify?.ok !== true || !entry.verify.checks?.length || entry.verify.checks.some((check) => check.ok !== true) || typeof entry.simulated !== 'boolean') return null;
    const files = ['sync.json', 'sent.json', 'hook.json', 'edit.edl.json'];
    if (!files.every((file) => entry.replay.files.includes(file))) return null;
    if (!entry.labelled?.file) return null;           // never play the unlabelled checked file
    const folder = demoUrl(entry.replay.dir);
    const video = demoUrl(entry.labelled.file);
    const [sync, sent, hook, edl, playable] = await Promise.all([
      read<BackendSync>(`${folder}/sync.json`, signal),
      read<BackendSent>(`${folder}/sent.json`, signal),
      read<BackendHook>(`${folder}/hook.json`, signal),
      read<BackendEdl>(`${folder}/edit.edl.json`, signal),
      fetch(video, { method: 'HEAD', signal }),
    ]);
    if (!playable.ok || !playable.headers.get('content-type')?.startsWith('video/')) return null;
    if (!edl.metrics || !Number.isFinite(edl.metrics.duration_s) || edl.metrics.duration_s <= 0 || !sent.bins || !sent.peaks) return null;
    return { video, simulated: entry.simulated, input: { sync: toSyncInfo(sync), sent: toSentData(sent, `backup_${step}`), hook: toHookInfo(hook), edl: toUiEdl(edl) } };
  } catch {
    return null;
  }
}
