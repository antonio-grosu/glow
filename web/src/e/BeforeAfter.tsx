import { useEffect, useImperativeHandle, useRef, useState, type Ref } from 'react';

export interface BeforeAfterHandle { restart: () => void }

/**
 * The before / after pair: both play from the start together, the "after" with sound; tapping a phone moves the sound
 * to it. `onAfterMounted` gets the "after" video (e.g. to drive the universe from its sound) and may return a cleanup.
 */
export function BeforeAfter({ beforeSrc, afterSrc, beforeLabel, afterLabel, onAfterMounted, ref }: {
  beforeSrc: string; afterSrc: string; beforeLabel: string; afterLabel: string;
  onAfterMounted?: (after: HTMLVideoElement) => (() => void) | void; ref?: Ref<BeforeAfterHandle>;
}) {
  const after = useRef<HTMLVideoElement>(null);
  const before = useRef<HTMLVideoElement>(null);
  const [sound, setSound] = useState<'after' | 'before'>('after');
  useEffect(() => {
    const A = after.current!, B = before.current!;
    A.currentTime = 0; B.currentTime = 0;
    const cleanup = onAfterMounted?.(A);
    A.muted = false; B.muted = true;
    void A.play().catch(() => { A.muted = true; void A.play(); });
    void B.play();
    return () => { cleanup?.(); };
  }, [onAfterMounted, afterSrc, beforeSrc]);
  useEffect(() => { if (after.current && before.current) { after.current.muted = sound !== 'after'; before.current.muted = sound !== 'before'; } }, [sound]);
  useImperativeHandle(ref, () => ({
    restart: () => { if (after.current && before.current) { after.current.currentTime = 0; before.current.currentTime = 0; void after.current.play(); void before.current.play(); } },
  }), []);
  return (
    <div className="pair">
      <figure className={sound === 'before' ? 'snd' : ''} onClick={() => setSound('before')}>
        <figcaption>{beforeLabel}</figcaption>
        <div className="ph"><video ref={before} src={beforeSrc} playsInline loop /></div>
        <span className="spk">{sound === 'before' ? '● sunet' : 'apasă pentru sunet'}</span>
      </figure>
      <figure className={`aft ${sound === 'after' ? 'snd' : ''}`} onClick={() => setSound('after')}>
        <figcaption>{afterLabel}</figcaption>
        <div className="ph glow"><video ref={after} src={afterSrc} playsInline loop /></div>
        <span className="spk">{sound === 'after' ? '● sunet' : 'apasă pentru sunet'}</span>
      </figure>
    </div>
  );
}
