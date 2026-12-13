import { useEffect, useRef, useState } from 'react';
import { Button } from '../../../design/Button';
import { Input } from '../../../design/Input';
import './staff.css';
import { errorCopy } from '../../../shared/errors';
import { checkReferenceFile, REFERENCE_EXTENSIONS, uploadReference, type FestivalEvent } from '../../../shared/events';
import { fmtBytes } from '../../../shared/format';
import { bucharestToIso, isoToBucharest } from '../../../shared/time';
import { UploadBroken } from '../../../shared/upload';

type Phase = { kind: 'idle' } | { kind: 'sending'; sent: number; total: number } | { kind: 'failed'; message: string };

const failureMessage = (error: unknown) => (error instanceof UploadBroken ? 'Încărcarea s-a întrerupt. Reia-o de la început.' : errorCopy(error));

export function ReferenceUpload({ event, onDone, onCancel }: { event: FestivalEvent; onDone: () => void; onCancel: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [fileProblem, setFileProblem] = useState<string | null>(null);
  const [startedAt, setStartedAt] = useState(() => isoToBucharest(event.starts_at));
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' });
  const abort = useRef<AbortController | null>(null);
  useEffect(() => () => abort.current?.abort(), []);

  const startedAtIso = bucharestToIso(startedAt);
  const sending = phase.kind === 'sending';

  const choose = (picked: File | undefined) => {
    setPhase({ kind: 'idle' });
    setFile(picked ?? null);
    setFileProblem(picked ? checkReferenceFile(picked) : null);
  };

  const send = async () => {
    if (!file || !startedAtIso || fileProblem) return;
    abort.current = new AbortController();
    setPhase({ kind: 'sending', sent: 0, total: file.size });
    try {
      await uploadReference(event.id, file, startedAtIso, (sent, total) => setPhase({ kind: 'sending', sent, total }), abort.current.signal);
      if (!abort.current.signal.aborted) onDone();
    } catch (error) {
      if (abort.current.signal.aborted) return;
      setPhase({ kind: 'failed', message: failureMessage(error) });
    }
  };

  const fraction = phase.kind === 'sending' && phase.total > 0 ? phase.sent / phase.total : 0;

  return (
    <div className="ev-upload">
      <Input label="Înregistrarea (video .mp4 .mov .m4v sau audio .wav .m4a .mp3, până la 10 GB)" type="file" accept={REFERENCE_EXTENSIONS.join(',')} disabled={sending} onChange={(e) => choose(e.target.files?.[0])} />
      {fileProblem && <p className="ev-error" role="alert">{fileProblem}</p>}
      <p className="ev-hint">Un video devine și camera de scenă a evenimentului. Cu un fișier audio, montajele folosesc doar imaginea fanilor.</p>
      <Input label="Când începe înregistrarea (ora României)" type="datetime-local" value={startedAt} disabled={sending} onChange={(e) => setStartedAt(e.target.value)} aria-invalid={!startedAtIso} />
      {!startedAtIso && <p className="ev-error" role="alert">Alege data și ora la care începe înregistrarea.</p>}
      {phase.kind === 'sending' && (
        <div className="ev-progress">
          <div className="ev-bar" role="progressbar" aria-label="Încărcarea înregistrării" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(fraction * 100)}>
            <i style={{ width: `${fraction * 100}%` }} />
          </div>
          <span className="ds-num">{Math.round(fraction * 100)}% · {fmtBytes(phase.sent)} din {fmtBytes(phase.total)}</span>
        </div>
      )}
      {phase.kind === 'failed' && <p className="ev-error" role="alert">{phase.message}</p>}
      <div className="ev-actions">
        <Button variant="secondary" onClick={send} disabled={!file || !!fileProblem || !startedAtIso || sending}>
          {phase.kind === 'failed' ? 'Reia încărcarea' : sending ? 'Se încarcă…' : 'Încarcă'}
        </Button>
        <Button variant="secondary" onClick={() => { abort.current?.abort(); onCancel(); }}>{sending ? 'Oprește' : 'Renunță'}</Button>
      </div>
    </div>
  );
}
