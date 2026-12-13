import { useEffect, useRef, useState } from 'react';
import { useUniverse, Hud } from '../App';
import { GALLERY, type FestivalId } from '../../shared/data';
import { isBackendReady, readClip, startRun, type ClipUpload, type RunStart } from '../../shared/backend';
import { errorCopy } from '../../shared/errors';
import { acceptsUploads, checkClipFile, checkRecordedAt, CLIP_ACCEPT, fallbackFestivals, fanTime, fetchFestivals, fileTime, noReferenceFor, readyEventAt, type FestivalOption } from '../../shared/festivals';
import { mediaUrl, posterUrl } from '../../shared/media';
import { go } from '../../shared/router';
import { setState, useStore } from '../../shared/store';
import { fmtBytes, fmtDur } from '../../shared/format';
import { UploadBroken } from '../../shared/upload';

const DUR: Record<string, number> = { fan_01: 24, fan_02: 20, fan_03: 10.4, fan_04: 10.4, fan_05: 10.4, fan_06: 10.4 };
const TIME: Record<string, string> = { fan_01: '00:41', fan_02: '00:42', fan_03: '00:44', fan_04: '00:44', fan_05: '00:44', fan_06: '00:44' };
const SHOW_EVENT_MS = 1300;

type Picked = { clipId: string; file: File | null; name: string; previewUrl: string; duration: number | null };
type Phase = { kind: 'idle' } | { kind: 'sending'; sent: number; total: number } | { kind: 'failed'; message: string } | { kind: 'sent'; run: RunStart };

let localClips = 0;

function useFestivals(): FestivalOption[] {
  const [festivals, setFestivals] = useState<FestivalOption[]>(fallbackFestivals);
  useEffect(() => {
    let active = true;
    fetchFestivals()
      .then((f) => { if (active) setFestivals(f); })
      .catch(() => { if (active) setFestivals(fallbackFestivals()); });
    return () => { active = false; };
  }, []);
  return festivals;
}

/** Launch a clip: the fan says which festival (and, optionally, when); GLOW finds the night and stage with a reference. */
export function Upload() {
  const uni = useUniverse();
  const festival = useStore((s) => s.festival);
  const demo = useStore((s) => s.demo);
  const festivals = useFestivals();
  const [picked, setPicked] = useState<Picked | null>(null);
  const [fileProblem, setFileProblem] = useState<string | null>(null);
  const [recordedLocal, setRecordedLocal] = useState('');
  const [fromFile, setFromFile] = useState(false);
  const [phase, setPhase] = useState<Phase>({ kind: 'idle' });
  const [drag, setDrag] = useState(false);
  const [tag, setTag] = useState({ x: -999, y: -999 });
  const [blur, setBlur] = useState(true);
  const fileInput = useRef<HTMLInputElement>(null);
  const abort = useRef<AbortController | null>(null);

  useEffect(() => { uni?.setShot(picked ? 'upload-focus' : 'upload'); }, [uni, picked, festival]);
  useEffect(() => {
    if (!picked || !uni) return;
    let raf = 0; const f = () => { const s = uni.screenOf(uni.home); setTag({ x: s.x, y: s.y }); raf = requestAnimationFrame(f); };
    f(); return () => cancelAnimationFrame(raf);
  }, [picked, uni]);
  const localPreview = picked?.file ? picked.previewUrl : null;
  useEffect(() => () => { if (localPreview) URL.revokeObjectURL(localPreview); }, [localPreview]);
  useEffect(() => () => abort.current?.abort(), []);

  const option = festivals.find((f) => f.id === festival) ?? fallbackFestivals().find((f) => f.id === festival)!;
  const time = checkRecordedAt(recordedLocal);
  const timeIso = 'iso' in time ? time.iso : null;
  const matched = timeIso ? readyEventAt(option, timeIso) : null;
  const fanIso = fanTime(timeIso, fromFile);
  const noReference = noReferenceFor(option, fanIso);
  const sending = phase.kind === 'sending' || phase.kind === 'sent';

  const reset = () => { abort.current?.abort(); setPhase({ kind: 'idle' }); };
  const pickGallery = (id: string) => { reset(); setFileProblem(null); setPicked({ clipId: id, file: null, name: `${id}.mp4`, previewUrl: mediaUrl(id), duration: DUR[id] }); setRecordedLocal(''); setFromFile(false); uni?.pulse(0.7); };
  const pickFile = (f?: File | null) => {
    if (!f) return;
    reset();
    const problem = checkClipFile(f);
    setFileProblem(problem);
    if (problem) return setPicked(null);
    setPicked({ clipId: `local-${++localClips}`, file: f, name: f.name, previewUrl: URL.createObjectURL(f), duration: null });
    setRecordedLocal(fileTime(f));
    setFromFile(true);
    uni?.pulse(0.9);
  };

  const launch = async () => {
    if (!picked || 'error' in time || sending) return;   // a missing reference is the server's call (it may accept a DEMO upload)
    abort.current = new AbortController();
    const signal = abort.current.signal;
    setPhase({ kind: 'sending', sent: 0, total: picked.file?.size ?? 0 });
    try {
      const ready = demo ? false : await isBackendReady();
      if (signal.aborted) return;   // the fan left the screen: nothing is uploaded
      if (!ready) {
        setState({ upload: picked.file && { clipId: picked.clipId, file: picked.file, festival, recordedAt: fanIso, run: null } });
        return go(`/studio/${picked.clipId}`);
      }
      const file = picked.file ?? await readClip(picked.previewUrl, picked.name, signal);
      if (signal.aborted) return;
      const upload: ClipUpload = { clipId: picked.clipId, file, festival, recordedAt: fanIso, run: null };
      const run = await startRun(upload, (sent, total) => setPhase({ kind: 'sending', sent, total }), signal);
      if (signal.aborted) return;
      setState({ upload: { ...upload, run } });
      setPhase({ kind: 'sent', run });
      uni?.pulse(1.2);
      window.setTimeout(() => { if (!signal.aborted) go(`/studio/${picked.clipId}`); }, SHOW_EVENT_MS);
    } catch (error) {
      if (signal.aborted) return;
      setPhase({ kind: 'failed', message: error instanceof UploadBroken ? 'Încărcarea s-a întrerupt. Încearcă din nou.' : errorCopy(error) });
    }
  };

  const festivalName = option.family === 'NIBIRU' ? `NIBIRU · ${option.name}` : option.name;
  const serverEvent = phase.kind === 'sent' ? phase.run.event : null;
  const eventText = serverEvent?.name ?? matched?.name ?? (phase.kind === 'sent' ? 'GLOW caută seara potrivită' : timeIso || 'error' in time ? null : 'GLOW caută printre serile cu înregistrare');
  const chip = phase.kind === 'sent' ? `GĂSIT · ${serverEvent?.name ?? `${festivalName} · GLOW caută seara`}` : `${festivalName}${matched ? ` · ${matched.stage} · ${matched.night}` : ''}`;
  const fraction = phase.kind === 'sending' && phase.total > 0 ? phase.sent / phase.total : 0;

  return (
    <div className={`upload ${picked ? 'has-sel' : ''} ${drag ? 'drag' : ''}`}
      onDragOver={(e) => { e.preventDefault(); setDrag(true); }} onDragLeave={() => setDrag(false)} onDrop={(e) => { e.preventDefault(); setDrag(false); pickFile(e.dataTransfer.files?.[0]); }}>
      {!picked ? (
        <>
          <div className="up-title">
            <span className="kicker">Clip nou</span>
            <h1 className="title-l">Lansează un clip în univers.</h1>
            <p>Spune-i lui GLOW la ce festival ai filmat. Ora e opțională: o ia din fișier când o are.</p>
          </div>
          <div className="drop-hint" onClick={() => fileInput.current?.click()}>
            <span className="ring" /><b>Trage un video oriunde pe ecran</b><u>sau caută în fișiere</u>
          </div>
          {fileProblem && <p className="up-problem" role="alert">{fileProblem}</p>}
          <Hud title="Galeria telefonului · azi noapte" code="6 video" className="gallery">
            <div className="gal-row">
              {GALLERY.map((id, i) => (
                <button key={id} className="gal" onClick={() => pickGallery(id)} style={{ animationDelay: `${0.1 + i * 0.05}s` }}>
                  <img src={posterUrl(id)} alt="" /><span className="g-t">{TIME[id]}</span><span className="g-d">{fmtDur(DUR[id])}</span>
                </button>
              ))}
            </div>
          </Hud>
        </>
      ) : (
        <>
          <div className="detected" style={{ left: tag.x, top: tag.y }}>
            <span className="d-line" />
            <span className="d-chip" key={chip}><i />{chip}</span>
          </div>
          <div className="sel-clip">
            <div className="holo-mini">
              <video src={picked.previewUrl} poster={picked.file ? undefined : posterUrl(picked.clipId)} muted autoPlay loop playsInline
                onLoadedMetadata={(e) => { const d = e.currentTarget.duration; if (Number.isFinite(d)) setPicked((p) => p && { ...p, duration: d }); }} />
            </div>
            <span className="fname">{picked.file ? picked.name : `VID_2027_0710_${TIME[picked.clipId].replace(':', '')}.mp4`}</span>
          </div>
          <Hud title="Ce știe deja GLOW" code="înainte de încărcare" className="found">
            <dl>
              <div>
                <dt><label htmlFor="up-festival">Festival</label></dt>
                <dd>
                  <select id="up-festival" className="up-select" value={festival} disabled={sending} onChange={(e) => { setPhase({ kind: 'idle' }); setState({ festival: e.target.value as FestivalId }); }}>
                    {festivals.map((f) => <option key={f.id} value={f.id}>{f.family === 'NIBIRU' ? `NIBIRU · ${f.name}` : f.name}{acceptsUploads(f) ? '' : ' · fără înregistrare oficială'}</option>)}
                  </select>
                </dd>
              </div>
              <div>
                <dt><label htmlFor="up-time">Când ai filmat</label></dt>
                <dd>
                  <span className="up-time">
                    <input id="up-time" type="datetime-local" className="up-select" value={recordedLocal} disabled={sending} aria-invalid={'error' in time}
                      onChange={(e) => { setPhase({ kind: 'idle' }); setRecordedLocal(e.target.value); setFromFile(false); }} />
                    {recordedLocal && <button type="button" className="lnk" disabled={sending} onClick={() => { setRecordedLocal(''); setFromFile(false); }}>Șterge</button>}
                  </span>
                  <small className={'error' in time ? 'up-field-error' : ''} role={'error' in time ? 'alert' : undefined}>{'error' in time ? time.error : fromFile && recordedLocal ? 'din fișier · ora României' : 'opțional · ora României'}</small>
                </dd>
              </div>
              <div><dt>Seara</dt><dd>{eventText ?? '—'}</dd></div>
              <div><dt>Durată</dt><dd>{picked.duration ? `${fmtDur(picked.duration)} · ${picked.file ? fmtBytes(picked.file.size) : 'vertical'}` : '—'}</dd></div>
            </dl>
            <label className="tg"><input type="checkbox" checked={blur} onChange={(e) => setBlur(e.target.checked)} /><span />Estompează fețele străinilor<small>în curând</small></label>
            <label className="tg"><input type="checkbox" checked readOnly /><span />Sunetul rămâne al tău<small>nimic fals</small></label>
          </Hud>
          <div className="launch">
            <button className="lnk" disabled={sending} onClick={() => { reset(); setPicked(null); }}>Alt clip</button>
            <div className="up-go">
              <button className="btn launch-btn" onClick={launch} disabled={'error' in time || sending}>
                {phase.kind === 'sending' ? `Se încarcă · ${Math.round(fraction * 100)}%` : phase.kind === 'sent' ? 'Intră în nucleu…' : phase.kind === 'failed' ? 'Încearcă din nou' : 'GLOW it'}
              </button>
              {phase.kind === 'sending' && (
                <span className="up-progress" role="progressbar" aria-label="Încărcarea clipului" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(fraction * 100)}><i style={{ width: `${fraction * 100}%` }} /></span>
              )}
              {noReference && phase.kind !== 'failed' && <p className="up-problem">Nu avem încă înregistrarea oficială pentru acest moment · GLOW încearcă oricum</p>}
              {phase.kind === 'failed' && <p className="up-problem" role="alert">{phase.message}</p>}
            </div>
            <span className="kicker">~25 s · 4 sonde</span>
          </div>
        </>
      )}
      <input ref={fileInput} type="file" accept={CLIP_ACCEPT} hidden onChange={(e) => { pickFile(e.target.files?.[0]); e.target.value = ''; }} />
    </div>
  );
}
