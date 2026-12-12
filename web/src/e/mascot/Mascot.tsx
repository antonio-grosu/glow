import { useEffect, useRef, useState, type CSSProperties } from 'react';
import { CRAB_PNG, DESIGNED_GLOW, groundPx, MascotStage, type MascotMood } from './stage';

export type { MascotMood };

/** The strip's height for a crab `size` px tall: room for the hop and the sparkles above it. */
export const stripHeight = (size: number) => Math.round(size * 1.75 + groundPx(size) + 12);

export interface MascotProps {
  /** 'walk' (default): roams along the bottom, stops now and then. 'idle': stands and breathes.
   *  'celebrate': hops with its claws up, again and again while the mood stays 'celebrate'. */
  mood?: MascotMood;
  /** the crab's height in CSS px (default 80, the size it was designed to read at) */
  size?: number;
  /** px between the bottom of the screen (plus the safe area) and the strip, e.g. above a bottom nav */
  bottom?: number;
  /** a tap on the crab itself makes it celebrate (default true); nothing else on the strip takes taps */
  tappable?: boolean;
  zIndex?: number;
  /** the fan's glow level from FE-19 (0 Scânteie .. 3 Supernova): how bright the sea glow shines. Leave it out for
   *  the crab as designed (level 1) */
  glow?: number;
}

/**
 * Glow, GLOW's mascot: a small Black Sea rock crab with its phone up, scuttling sideways along the bottom of the
 * screen. It is a fixed, transparent overlay with `pointer-events: none`, so it never blocks the page; only the
 * crab itself can be tapped. The model and its actions are built in Blender by art/mascot/build_crab.py.
 *
 * Drop it into a page with one line (FE-07, the Perks page), after `import { Mascot } from '../mascot/Mascot';`:
 *
 *     <Mascot mood={justUnlocked ? 'celebrate' : 'walk'} />
 *
 * Phones first: pixel ratio capped at 2, no frames while the tab is hidden or the strip is off screen, 30 fps
 * while it stands still. With prefers-reduced-motion it stands still (claws up for 'celebrate') and never walks.
 * Without WebGL, or if the model fails to load, it shows the PNG still instead.
 */
export function Mascot({ mood = 'walk', size = 80, bottom = 0, tappable = true, zIndex = 30, glow }: MascotProps) {
  const host = useRef<HTMLDivElement>(null);
  const hit = useRef<HTMLButtonElement>(null);
  const stage = useRef<MascotStage | null>(null);
  const moodRef = useRef(mood);
  const sizeRef = useRef(size);
  const glowRef = useRef(glow);
  const [failed, setFailed] = useState(false);
  moodRef.current = mood;
  sizeRef.current = size;
  glowRef.current = glow;

  useEffect(() => {
    if (failed) return;
    let s: MascotStage;
    try {
      s = new MascotStage(host.current!, { size: sizeRef.current, hit: hit.current, onError: () => setFailed(true) });
    } catch {
      setFailed(true);   // never take the page down: show the PNG
      return;
    }
    if (glowRef.current !== undefined) s.setGlow(glowRef.current);
    s.setMood(moodRef.current);
    stage.current = s;
    return () => { s.dispose(); stage.current = null; };
  }, [failed, tappable]);

  useEffect(() => { stage.current?.setMood(mood); }, [mood]);
  useEffect(() => { stage.current?.setSize(size); }, [size]);
  useEffect(() => { stage.current?.setGlow(glow ?? DESIGNED_GLOW); }, [glow]);   // left out again: as designed

  const strip: CSSProperties = {
    position: 'fixed', left: 0, right: 0, bottom: `calc(${bottom}px + env(safe-area-inset-bottom, 0px))`,
    height: stripHeight(size), pointerEvents: 'none', zIndex, contain: 'strict',
  };
  if (failed) {
    return (
      <div style={strip} aria-hidden="true">
        <img src={CRAB_PNG} alt="" style={{ position: 'absolute', right: 12, bottom: 0, height: Math.round(size * 1.25) }} />
      </div>
    );
  }
  return (
    <div ref={host} style={strip} data-mascot="glow-crab">
      {tappable && (
        <button
          ref={hit}
          type="button"
          tabIndex={-1}
          aria-hidden="true"
          onClick={() => stage.current?.celebrate()}
          style={{
            position: 'absolute', left: 0, bottom: 0, padding: 0, border: 0, background: 'transparent', cursor: 'pointer',
            pointerEvents: 'auto', visibility: 'hidden', touchAction: 'manipulation', WebkitTapHighlightColor: 'transparent',
            willChange: 'transform', zIndex: 1,
          }}
        />
      )}
    </div>
  );
}
