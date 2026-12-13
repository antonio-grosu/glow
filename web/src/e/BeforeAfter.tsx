import { useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react';

export interface BeforeAfterHandle { restart: () => void }

async function playVideo(video: HTMLVideoElement, mutedFallback = false): Promise<boolean> {
  try { await video.play(); return true; }
  catch {
    if (!mutedFallback || video.muted) return false;
    video.muted = true;
    try { await video.play(); return true; } catch { return false; }
  }
}

export function BeforeAfter({ beforeSrc, afterSrc, beforeLabel, afterLabel, onAfterMounted, ref }: {
  beforeSrc: string; afterSrc: string; beforeLabel: string; afterLabel: string;
  onAfterMounted?: (after: HTMLVideoElement) => (() => void) | void; ref?: Ref<BeforeAfterHandle>;
}) {
  const after = useRef<HTMLVideoElement>(null);
  const before = useRef<HTMLVideoElement>(null);
  const mounted = useRef(false);
  const [sound, setSound] = useState<'after' | 'before'>('after');
  const [blocked, setBlocked] = useState(false);
  useEffect(() => {
    mounted.current = true;
    let active = true;
    const A = after.current!, B = before.current!;
    A.currentTime = 0; B.currentTime = 0;
    A.muted = false; B.muted = true;
    const cleanup = onAfterMounted?.(A);
    void Promise.all([playVideo(A, true), beforeSrc ? playVideo(B) : Promise.resolve(true)]).then((played) => {
      if (active) setBlocked(played.some((ok) => !ok));
      else { A.pause(); B.pause(); }
    });
    return () => { active = false; mounted.current = false; A.pause(); B.pause(); cleanup?.(); };
  }, [onAfterMounted, afterSrc, beforeSrc]);
  useEffect(() => {
    if (after.current && before.current) { after.current.muted = sound !== 'after'; before.current.muted = sound !== 'before'; }
  }, [sound]);

  const restart = () => {
    const A = after.current, B = before.current;
    if (!A || !B) return;
    A.currentTime = 0; B.currentTime = 0;
    void Promise.all([playVideo(A, true), beforeSrc ? playVideo(B) : Promise.resolve(true)]).then((played) => {
      if (mounted.current) setBlocked(played.some((ok) => !ok));
      else { A.pause(); B.pause(); }
    });
  };
  useImperativeHandle(ref, () => ({ restart }));

  const listen = (target: 'before' | 'after') => {
    setSound(target);
    const video = target === 'before' ? before.current : after.current;
    if (video) {
      video.muted = false;
      void playVideo(video).then((played) => {
        if (mounted.current) setBlocked(!played);
        else video.pause();
      });
    }
  };
  return (
    <div className="pair">
      <figure className={sound === 'before' ? 'snd' : ''}>
        <figcaption>{beforeLabel}</figcaption>
        <button className="sound-toggle" aria-label={`Ascultă ${beforeLabel}`} aria-pressed={sound === 'before'} onClick={() => listen('before')} disabled={!beforeSrc}>
          <span className="ph"><video ref={before} src={beforeSrc || undefined} playsInline loop /></span>
          <span className="spk">{!beforeSrc ? 'Originalul nu este disponibil' : sound === 'before' ? 'Sunet activ' : 'Ascultă originalul'}</span>
        </button>
      </figure>
      <figure className={`aft ${sound === 'after' ? 'snd' : ''}`}>
        <figcaption>{afterLabel}</figcaption>
        <button className="sound-toggle" aria-label={`Ascultă ${afterLabel}`} aria-pressed={sound === 'after'} onClick={() => listen('after')}>
          <span className="ph"><video ref={after} src={afterSrc} playsInline loop /></span>
          <span className="spk">{sound === 'after' ? 'Sunet activ' : 'Ascultă montajul'}</span>
        </button>
      </figure>
      {blocked && <p className="playback-note" role="status">Redarea nu a pornit. <button className="btn-o" onClick={restart}>Pornește clipurile</button></p>}
    </div>
  );
}
