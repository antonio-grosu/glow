import { useCallback, useEffect, useRef, useState } from 'react';
import {
  concertTime, CREW_CLIP_LIMIT, deleteCrewClip, fetchTimeline, isSyncing, overlapText, POLL_MS, STATUS_LABEL, timelineLayout, uploadCrewClip, whyNotText,
  type CrewClip, type CrewTimeline,
} from '../../shared/crewClips';
import { errorCopy } from '../../shared/errors';
import { checkClipFile, CLIP_ACCEPT } from '../../shared/festivals';

type Load = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; timeline: CrewTimeline; stale: boolean };
type Upload = { key: number; file: File; percent: number; state: 'sending' | 'failed' | 'refused'; message: string };

/** The crew's videos (US-09): drop several at once, watch SYNC place them on the concert, see where friends overlap. */
export function CrewVideos({ crewId }: { crewId: string }) {
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [drag, setDrag] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const nextKey = useRef(0);
  const aborts = useRef(new Map<number, AbortController>());

  const refresh = useCallback(async () => {
    try {
      setLoad({ kind: 'ready', timeline: await fetchTimeline(crewId), stale: false });
    } catch (error) {
      setLoad((l) => (l.kind === 'ready' ? { ...l, stale: true } : { kind: 'error', message: errorCopy(error) }));
    }
  }, [crewId]);
  useEffect(() => { void refresh(); }, [refresh]);
  useEffect(() => {
    if (load.kind !== 'ready' || !(load.stale || isSyncing(load.timeline))) return;
    const timer = setTimeout(() => void refresh(), POLL_MS);
    return () => clearTimeout(timer);
  }, [load, refresh]);
  useEffect(() => {
    const running = aborts.current;
    return () => running.forEach((controller) => controller.abort());
  }, []);

  const patch = (key: number, change: Partial<Upload>) => setUploads((list) => list.map((u) => (u.key === key ? { ...u, ...change } : u)));
  const send = async (upload: Upload) => {
    const controller = new AbortController();
    aborts.current.set(upload.key, controller);
    patch(upload.key, { state: 'sending', percent: 0, message: '' });
    try {
      await uploadCrewClip(crewId, upload.file, (sent, total) => patch(upload.key, { percent: total ? Math.round((sent / total) * 100) : 0 }), controller.signal);
      setUploads((list) => list.filter((u) => u.key !== upload.key));
      void refresh();
    } catch (error) {
      if (!controller.signal.aborted) patch(upload.key, { state: 'failed', message: errorCopy(error) });
    } finally {
      aborts.current.delete(upload.key);
    }
  };

  const clipCount = load.kind === 'ready' ? load.timeline.clips.length : 0;
  const addFiles = (files: FileList | null) => {
    if (!files?.length) return;
    let room = CREW_CLIP_LIMIT - clipCount - uploads.filter((u) => u.state !== 'refused').length;
    const added = [...files].map((file): Upload => {
      const problem = checkClipFile(file) ?? (room <= 0 ? `Un crew are cel mult ${CREW_CLIP_LIMIT} de videoclipuri.` : null);
      if (!problem) room -= 1;
      return { key: nextKey.current++, file, percent: 0, state: problem ? 'refused' : 'sending', message: problem ?? '' };
    });
    setUploads((list) => [...list, ...added]);
    added.filter((u) => u.state === 'sending').forEach((u) => void send(u));
  };
  const dismiss = (key: number) => setUploads((list) => list.filter((u) => u.key !== key));

  return (
    <section className="crew-videos" aria-label="Videoclipurile crew-ului">
      <div
        className={`crew-drop${drag ? ' on' : ''}`}
        onDragOver={(e) => { e.preventDefault(); setDrag(true); }}
        onDragLeave={() => setDrag(false)}
        onDrop={(e) => { e.preventDefault(); setDrag(false); addFiles(e.dataTransfer.files); }}
      >
        <b>Aruncă aici videoclipurile din seara asta</b>
        <span>.mp4, .mov, .m4v · mai multe deodată · până la 1 GB fiecare</span>
        <button className="btn-o" onClick={() => fileInput.current?.click()}>Alege videoclipuri</button>
        <input ref={fileInput} type="file" accept={CLIP_ACCEPT} multiple hidden onChange={(e) => { addFiles(e.target.files); e.target.value = ''; }} />
      </div>
      {uploads.length > 0 && (
        <ul className="crew-uploads" aria-label="Încărcări">
          {uploads.map((u) => <UploadRow key={u.key} upload={u} onRetry={() => void send(u)} onDismiss={() => dismiss(u.key)} />)}
        </ul>
      )}
      {load.kind === 'loading' && <p className="clips-state" role="status">Se încarcă videoclipurile…</p>}
      {load.kind === 'error' && (
        <div className="clips-state" role="alert">
          <p>Nu am putut încărca videoclipurile. {load.message}</p>
          <button className="btn-o" onClick={() => void refresh()}>Încearcă din nou</button>
        </div>
      )}
      {load.kind === 'ready' && <Videos crewId={crewId} timeline={load.timeline} stale={load.stale} onChanged={() => void refresh()} />}
    </section>
  );
}

function UploadRow({ upload, onRetry, onDismiss }: { upload: Upload; onRetry: () => void; onDismiss: () => void }) {
  return (
    <li className={upload.state}>
      <span className="crew-upload-name">{upload.file.name}</span>
      {upload.state === 'sending' && (
        <span className="crew-upload-bar" role="progressbar" aria-label={`Se încarcă ${upload.file.name}`} aria-valuenow={upload.percent} aria-valuemin={0} aria-valuemax={100}>
          <i style={{ width: `${upload.percent}%` }} />
        </span>
      )}
      {upload.state !== 'sending' && <span className="crew-error" role="alert">{upload.message}</span>}
      {upload.state === 'failed' && <button className="lnk" onClick={onRetry}>Reîncearcă</button>}
      {upload.state !== 'sending' && <button className="lnk" onClick={onDismiss}>Închide</button>}
    </li>
  );
}

function Videos({ crewId, timeline, stale, onChanged }: { crewId: string; timeline: CrewTimeline; stale: boolean; onChanged: () => void }) {
  const full = timeline.clips.length >= CREW_CLIP_LIMIT;
  return (
    <>
      {stale && <p className="clips-note" role="status">Nu am putut actualiza videoclipurile · reîncerc</p>}
      {full && <p className="crew-empty" role="status">Crew-ul are {CREW_CLIP_LIMIT} de videoclipuri, cât încape. Ștergeți unul ca să adăugați altul.</p>}
      {!timeline.clips.length && <p className="crew-empty">Niciun videoclip încă. Fiecare membru își aruncă aici videoclipurile din aceeași seară.</p>}
      <Timeline timeline={timeline} />
      <div className="crew-combine">
        <button className="btn" disabled={!timeline.can_combine}>Faceți clipul crew-ului</button>
        {!timeline.can_combine && timeline.why_not && <p>{whyNotText(timeline.why_not)}</p>}
      </div>
      {timeline.clips.length > 0 && (
        <ul className="crew-clips" aria-label="Videoclipuri">
          {timeline.clips.map((clip) => <ClipRow key={clip.id} crewId={crewId} clip={clip} onDeleted={onChanged} />)}
        </ul>
      )}
    </>
  );
}

function Timeline({ timeline }: { timeline: CrewTimeline }) {
  const layout = timelineLayout(timeline);
  if (!layout) return null;
  return (
    <figure className="crew-timeline" aria-label="Pe concert">
      <div className="crew-lanes">
        <span className="crew-bands" aria-hidden="true">
          {layout.bands.map(({ overlap, left, width }) => <span key={`${overlap.start_s}-${overlap.end_s}`} className="crew-band" style={{ left: `${left}%`, width: `${width}%` }} />)}
        </span>
        {layout.bars.map(({ clip, left, width }) => (
          <div key={clip.id} className="crew-lane">
            <span className="crew-lane-name">{clip.user.display_name}</span>
            <span className={`crew-bar${clip.mine ? ' mine' : ''}`} style={{ left: `${left}%`, width: `${width}%` }} title={clip.original_name} />
          </div>
        ))}
      </div>
      <figcaption>
        {timeline.overlaps.length
          ? <ul>{timeline.overlaps.map((o) => <li key={`${o.start_s}-${o.end_s}`}>{overlapText(o)}</li>)}</ul>
          : <p>Videoclipurile plasate nu se suprapun încă.</p>}
      </figcaption>
    </figure>
  );
}

function ClipRow({ crewId, clip, onDeleted }: { crewId: string; clip: CrewClip; onDeleted: () => void }) {
  const [preview, setPreview] = useState(false);
  const [removing, setRemoving] = useState<'idle' | 'confirm' | 'sending' | string>('idle');
  const remove = async () => {
    setRemoving('sending');
    try {
      await deleteCrewClip(crewId, clip.id);
      onDeleted();
    } catch (error) {
      setRemoving(errorCopy(error));
    }
  };
  return (
    <li className={`crew-clip ${clip.status}`}>
      {clip.poster_url ? <img src={clip.poster_url} alt="" /> : <span className="crew-clip-blank" />}
      <span className="crew-clip-info">
        <b>{clip.user.display_name}{clip.mine && ' (tu)'}</b>
        <span>{clip.original_name}{clip.duration_s !== null && ` · ${concertTime(clip.duration_s)}`}</span>
        <em className="crew-status">{STATUS_LABEL[clip.status]}</em>
      </span>
      <span className="crew-clip-actions">
        <button className="lnk" aria-expanded={preview} onClick={() => setPreview(!preview)}>{preview ? 'Ascunde' : 'Vezi'}</button>
        {clip.mine && removing === 'idle' && <button className="lnk" onClick={() => setRemoving('confirm')}>Șterge</button>}
      </span>
      {preview && <video className="crew-preview" src={clip.video_url} poster={clip.poster_url ?? undefined} controls playsInline preload="metadata" />}
      {removing !== 'idle' && (
        <div className="post-confirm" role="alertdialog" aria-label={`Șterge ${clip.original_name}`}>
          <span>Ștergi videoclipul din crew?</span>
          <button className="btn-o" disabled={removing === 'sending'} onClick={() => void remove()}>{removing === 'sending' ? 'Se șterge…' : 'Da, șterge'}</button>
          <button className="lnk" onClick={() => setRemoving('idle')}>Renunță</button>
          {removing !== 'confirm' && removing !== 'sending' && <span className="crew-error" role="alert">{removing}</span>}
        </div>
      )}
    </li>
  );
}
