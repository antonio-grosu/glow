import { useCallback, useEffect, useRef, useState } from 'react';
import { ApiError } from '../../shared/api';
import { BADGE, badgeOf, titleOf, whenOf, whyFailed } from '../../shared/clips';
import {
  concertTime, CREW_CLIP_LIMIT, crewEditPath, crewRunPath, crewRunToFollow, deleteCrewClip, editInProgress, fetchTimeline, freeSlots, IDLE_POLL_MS, isQueueFull, isRetryable,
  needsPolling, overlapText, POLL_MS, STATUS_LABEL, timelineLayout, uploadCrewClip, whyNotText, type CrewClip, type CrewEdit, type CrewTimeline,
} from '../../shared/crewClips';
import { errorCopy } from '../../shared/errors';
import { checkClipFile, CLIP_ACCEPT } from '../../shared/festivals';
import { go } from '../../shared/router';

type Load = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; timeline: CrewTimeline; stale: boolean };
/**
 * pending: just added (or retried), waiting for the fresh timeline that says whether one of the fan's 5 SYNC places
 * (BE-11) is free; nothing is shown yet, so a video that starts at once never flashes "În coadă". queued: that timeline
 * had no free place, so it waits for one. Both start when a fresh timeline arrives, which already counts the videos just
 * sent; heldBy is the timeline on which the server still said the places were full, so the video waits for a newer one.
 * failed: can be tried again; refused: cannot.
 */
type Upload = {
  key: number; file: File; percent: number; state: 'pending' | 'queued' | 'sending' | 'failed' | 'refused'; message: string; heldBy: CrewTimeline | null;
};
const isWaiting = (upload: Upload) => upload.state === 'pending' || upload.state === 'queued';

/** The crew's videos (US-09): drop several at once, watch SYNC place them on the concert, see where friends overlap. */
export function CrewVideos({ crewId }: { crewId: string }) {
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [drag, setDrag] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const nextKey = useRef(0);
  const lastRequest = useRef(0);
  const aborts = useRef(new Map<number, AbortController>());

  const refresh = useCallback(async () => {
    const request = ++lastRequest.current;
    try {
      const timeline = await fetchTimeline(crewId);
      if (request === lastRequest.current) setLoad({ kind: 'ready', timeline, stale: false });
    } catch (error) {
      if (request === lastRequest.current) setLoad((l) => (l.kind === 'ready' ? { ...l, stale: true } : { kind: 'error', message: errorCopy(error) }));
    }
  }, [crewId]);
  useEffect(() => { void refresh(); }, [refresh]);
  const waiting = uploads.some(isWaiting);
  useEffect(() => {
    if (load.kind !== 'ready') return;
    const busy = load.stale || waiting || needsPolling(load.timeline);
    const timer = setTimeout(() => { if (busy || document.visibilityState === 'visible') void refresh(); }, busy ? POLL_MS : IDLE_POLL_MS);
    return () => clearTimeout(timer);
  }, [load, waiting, refresh]);
  useEffect(() => {
    const onVisible = () => { if (document.visibilityState === 'visible') void refresh(); };
    document.addEventListener('visibilitychange', onVisible);
    return () => document.removeEventListener('visibilitychange', onVisible);
  }, [refresh]);
  useEffect(() => {
    const running = aborts.current;
    return () => running.forEach((controller) => controller.abort());
  }, []);

  const patch = (key: number, change: Partial<Upload>) => setUploads((list) => list.map((u) => (u.key === key ? { ...u, ...change } : u)));
  const send = async (upload: Upload, timeline: CrewTimeline) => {
    const controller = new AbortController();
    aborts.current.set(upload.key, controller);
    patch(upload.key, { state: 'sending', percent: 0, message: '' });
    try {
      await uploadCrewClip(crewId, upload.file, (sent, total) => patch(upload.key, { percent: total ? Math.round((sent / total) * 100) : 0 }), controller.signal);
      setUploads((list) => list.filter((u) => u.key !== upload.key));
      void refresh();
    } catch (error) {
      if (controller.signal.aborted) return;
      if (isQueueFull(error)) patch(upload.key, { state: 'queued', percent: 0, heldBy: timeline });
      else patch(upload.key, { state: isRetryable(error) ? 'failed' : 'refused', message: errorCopy(error) });
    } finally {
      aborts.current.delete(upload.key);
    }
  };

  useEffect(() => {
    if (load.kind !== 'ready') return;
    const free = freeSlots(load.timeline, aborts.current.size);
    const ready = uploads.filter((u) => isWaiting(u) && u.heldBy !== load.timeline && !aborts.current.has(u.key));
    ready.slice(0, free).forEach((u) => void send(u, load.timeline));
    // the rest found no free place on this timeline: now they really wait ("În coadă")
    const held = new Set(ready.slice(free).filter((u) => u.state === 'pending').map((u) => u.key));
    if (held.size) setUploads((list) => list.map((u) => (held.has(u.key) && u.state === 'pending' ? { ...u, state: 'queued' } : u)));
  }, [load]);

  const clipCount = load.kind === 'ready' ? load.timeline.clips.length : 0;
  const addFiles = (files: FileList | null) => {
    if (!files?.length) return;
    let room = CREW_CLIP_LIMIT - clipCount - uploads.filter((u) => u.state !== 'refused').length;
    const added = [...files].map((file): Upload => {
      const problem = checkClipFile(file) ?? (room <= 0 ? `Crew-ul are deja ${CREW_CLIP_LIMIT} de clipuri.` : null);
      if (!problem) room -= 1;
      return { key: nextKey.current++, file, percent: 0, state: problem ? 'refused' : 'pending', message: problem ?? '', heldBy: null };
    });
    setUploads((list) => [...list, ...added]);
    void refresh();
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
        <b>Trageți aici videoclipurile din aceeași seară</b>
        <span>.mp4, .mov, .m4v · mai multe deodată · până la 1 GB fiecare</span>
        <button className="btn-o" onClick={() => fileInput.current?.click()}>Alege videoclipuri</button>
        <input ref={fileInput} type="file" accept={CLIP_ACCEPT} multiple hidden onChange={(e) => { addFiles(e.target.files); e.target.value = ''; }} />
      </div>
      {uploads.length > 0 && (
        <ul className="crew-uploads" aria-label="Încărcări">
          {uploads.map((u) => <UploadRow key={u.key} upload={u} onRetry={() => { patch(u.key, { state: 'pending', message: '', heldBy: null }); void refresh(); }} onDismiss={() => dismiss(u.key)} />)}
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
      {upload.state === 'queued' && <span className="crew-queued" role="status">În coadă · pornește când se eliberează un loc</span>}
      {(upload.state === 'failed' || upload.state === 'refused') && <span className="crew-error" role="alert">{upload.message}</span>}
      {upload.state === 'failed' && <button className="lnk" onClick={onRetry}>Reîncearcă</button>}
      {(upload.state === 'failed' || upload.state === 'refused') && <button className="lnk" onClick={onDismiss}>Închide</button>}
    </li>
  );
}

const isUnplaced = (clip: CrewClip) => clip.status === 'not_placed' || clip.status === 'failed';

function Videos({ crewId, timeline, stale, onChanged }: { crewId: string; timeline: CrewTimeline; stale: boolean; onChanged: () => void }) {
  const full = timeline.clips.length >= CREW_CLIP_LIMIT;
  const unplaced = timeline.clips.filter(isUnplaced);
  const listed = timeline.clips.filter((clip) => !isUnplaced(clip));
  return (
    <>
      {stale && <p className="clips-note" role="status">Nu am putut actualiza videoclipurile · reîncerc</p>}
      {full && <p className="crew-empty" role="status">Crew-ul are deja {CREW_CLIP_LIMIT} de clipuri. Ștergeți unul ca să adăugați altul.</p>}
      {!timeline.clips.length && <p className="crew-empty">Niciun videoclip încă. Fiecare membru își adaugă aici videoclipurile din aceeași seară.</p>}
      <Timeline timeline={timeline} />
      <Combine crewId={crewId} timeline={timeline} onRefused={onChanged} />
      {timeline.edits.length > 0 && <Edits crewId={crewId} edits={timeline.edits} />}
      {listed.length > 0 && (
        <ul className="crew-clips" aria-label="Videoclipuri">
          {listed.map((clip) => <ClipRow key={clip.id} crewId={crewId} clip={clip} onDeleted={onChanged} />)}
        </ul>
      )}
      {unplaced.length > 0 && (
        <section className="crew-unplaced" aria-label="Nu le-am găsit în concert">
          <h3>Nu le-am găsit în concert</h3>
          <p>Nu intră în clipul crew-ului.</p>
          <ul className="crew-clips">
            {unplaced.map((clip) => <ClipRow key={clip.id} crewId={crewId} clip={clip} onDeleted={onChanged} />)}
          </ul>
        </section>
      )}
    </>
  );
}

/** "Faceți clipul crew-ului" starts a crew edit and opens it in the studio; while one is being made, it opens that one. */
function Combine({ crewId, timeline, onRefused }: { crewId: string; timeline: CrewTimeline; onRefused: () => void }) {
  const [starting, setStarting] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const running = editInProgress(timeline);
  const open = (id: string) => go(crewRunPath('studio', id, crewId));
  const start = async () => {
    setStarting(true);
    setProblem(null);
    try {
      open(await crewRunToFollow(crewId));
    } catch (error) {
      setProblem(errorCopy(error));
      if (error instanceof ApiError && error.code === 'cannot_combine') onRefused();
    } finally {
      setStarting(false);
    }
  };
  if (running) {
    return (
      <div className="crew-combine">
        <button className="btn" onClick={() => open(running.id)}>Vezi clipul în lucru</button>
        <p role="status">GLOW face clipul crew-ului acum.</p>
      </div>
    );
  }
  return (
    <div className="crew-combine">
      <button className="btn" disabled={!timeline.can_combine || starting} onClick={() => void start()}>
        {starting ? 'Pornesc…' : timeline.edits.length ? 'Faceți din nou' : 'Faceți clipul crew-ului'}
      </button>
      {!timeline.can_combine && <p>{whyNotText(timeline)}</p>}
      {problem && <p className="crew-error" role="alert">{problem}</p>}
    </div>
  );
}

/** "Clipurile crew-ului": every version the crew made, the newest first. */
function Edits({ crewId, edits }: { crewId: string; edits: CrewEdit[] }) {
  return (
    <section className="crew-edits" aria-label="Clipurile crew-ului">
      <h3>Clipurile crew-ului</h3>
      <ul>
        {edits.map((edit, i) => <EditRow key={edit.id} crewId={crewId} edit={edit} version={edits.length - i} />)}
      </ul>
    </section>
  );
}

function EditRow({ crewId, edit, version }: { crewId: string; edit: CrewEdit; version: number }) {
  const badge = badgeOf(edit);
  return (
    <li className={`crew-clip crew-edit ${badge}`}>
      {edit.poster_url ? <img src={edit.poster_url} alt="" /> : <span className="crew-clip-blank" />}
      <span className="crew-clip-info">
        <b>Versiunea {version}{edit.started_by_me && ' · pornită de tine'}</b>
        <span>{whenOf(edit)}{edit.sync?.status === 'ok' && ` · ${titleOf(edit)}`}</span>
        <em className="crew-status">{BADGE[badge]}</em>
        {badge === 'failed' && <small className="crew-error">{edit.error_code === 'cannot_combine' ? 'CREW nu a putut combina videoclipurile. Adăugați altele.' : whyFailed(edit)}</small>}
      </span>
      <span className="crew-clip-actions">
        <button className="lnk" onClick={() => go(crewEditPath(crewId, edit))}>{badge === 'ready' ? 'Vezi' : badge === 'working' ? 'Urmărește' : 'Detalii'}</button>
        {edit.download_url && <a className="lnk" href={edit.download_url} download>Descarcă</a>}
      </span>
    </li>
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
            <span className={`crew-bar${clip.mine ? ' mine' : ''}`} style={{ left: `${left}%`, width: `${width}%` }} title={clip.mine ? clip.original_name : undefined} />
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
        <span>{[clip.mine && clip.original_name, clip.duration_s !== null && concertTime(clip.duration_s)].filter(Boolean).join(' · ')}</span>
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
