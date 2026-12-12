import { useEffect, useLayoutEffect, useRef, useState, type CSSProperties } from 'react';
import { moodFor, moodWhileSpeaking, type CrabMood, type MascotLine } from '../../shared/mascot-copy';
import { Mascot } from './Mascot';
import { MascotSays } from './MascotSays';
import { readFlag, seenKey, setMascotHidden, useMascotHidden, writeFlag } from './prefs';
import { bubbleFromLeft, crabSize, laneWidth, overlaps, standOn as standOnBox, stripHeight } from './spot';
import { CRAB_PNG, groundPx } from './stage';
import './mascot.css';

/** Glow comes in once the screen's own entrance animations are over (about 1.2 s on Clips and Result). */
const INTRO_MS = 1200;
/** A happy line: one hop (Celebrate is 1.8 s), then Glow stands and lets the fan read. */
const CELEBRATE_MS = 2000;

export interface MascotSpotProps {
  /** which screen: its fallback corner in mascot.css (`.glow-spot--<place>`) */
  place: string;
  /** what Glow says here, one line after another; empty: Glow is just there */
  lines: readonly MascotLine[];
  /** say the lines only the first time this browser opens the screen (flag `glow.mascot.seen.<once>`) */
  once?: string;
  /** a CSS selector: the crab stands on the top edge of this element (its right end); else the place's corner */
  standOn?: string;
  /** CSS selectors Glow must never cover (e.g. the before/after videos): if it would, it stays away, no WebGL */
  avoid?: readonly string[];
  /** while Glow is hidden, show a small "Arată-l pe Glow" link in its place */
  offerShow?: boolean;
  /** the bubble beside the crab (towards the middle of the screen) instead of above it: for screens with little height */
  beside?: boolean;
}

/**
 * Glow in one place of the app: Pica's crab (Mascot) in a lane just wider than itself, with its speech bubble
 * above it. MascotHost picks the place and the lines, e.g. on Clipurile mele:
 *
 *     <MascotSpot place="clips" lines={SCRIPTS.clipsFirstRun} once="clips-tips" standOn=".probes-legend" offerShow />
 *
 * - While a line shows the crab stands (it may hop for a happy line); the lane is too narrow for it to walk away.
 * - The crab is decorative (aria-hidden); the bubble sits in an aria-live="polite" region.
 * - "Ascunde-l pe Glow" hides Glow everywhere (prefs.ts); hidden, no Mascot is mounted, so no WebGL is created.
 * - Reduced motion: Mascot shows a still pose; the bubble appears without animation.
 * - Never on staff screens or over the studio's agents: MascotHost places it on fan screens only (places.ts),
 *   and `avoid` keeps it off the before/after videos.
 */
export function MascotSpot({ place, lines, once, standOn, avoid, offerShow, beside }: MascotSpotProps) {
  const hidden = useMascotHidden();
  const spot = useRef<HTMLDivElement>(null);
  const showLink = useRef<HTMLButtonElement>(null);
  const focusShow = useRef(false);
  const [ready, setReady] = useState(false);
  const [, setResized] = useState(0);
  const [pos, setPos] = useState<{ left: number; bottom: number } | null>(null);
  const [fromLeft, setFromLeft] = useState(true);
  const [blocked, setBlocked] = useState(false);
  const [open, setOpen] = useState(() => lines.length > 0 && !(once && readFlag(seenKey(once))));
  const [step, setStep] = useState(0);
  const [calm, setCalm] = useState(false);

  const size = crabSize(window.innerWidth);
  const ground = groundPx(size);
  const current = ready && open ? lines[Math.min(step, lines.length - 1)] : undefined;

  // the crab's mood: what the line is about, standing while it talks; one hop for a happy line, then it stands
  const base: CrabMood = current ? moodWhileSpeaking(moodFor(current.event)) : 'walk';
  useEffect(() => {
    setCalm(false);
    if (base !== 'celebrate') return;
    const t = window.setTimeout(() => setCalm(true), CELEBRATE_MS);
    return () => window.clearTimeout(t);
  }, [base, step]);
  const mood: CrabMood = base === 'celebrate' && calm ? 'idle' : base;

  // come in after the screen's entrance, then follow the window's size
  useEffect(() => {
    const t = window.setTimeout(() => setReady(true), INTRO_MS);
    let raf = 0;
    const onResize = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => setResized((n) => n + 1)); };
    window.addEventListener('resize', onResize);
    return () => { window.clearTimeout(t); cancelAnimationFrame(raf); window.removeEventListener('resize', onResize); };
  }, []);

  // where the lane goes: on top of `standOn`, else the place's corner (CSS); then which way the bubble opens and
  // whether Glow would cover anything in `avoid`. Runs after every render (a few rects): only changes cause a render.
  useLayoutEffect(() => {
    if (!ready) return;
    const anchor = standOn ? document.querySelector(standOn)?.getBoundingClientRect() : undefined;
    const next = anchor && anchor.width > 0 ? standOnBox(anchor, { width: window.innerWidth, height: window.innerHeight }, size, ground) : null;
    if (next?.left !== pos?.left || next?.bottom !== pos?.bottom) { setPos(next); return; }   // measure again once placed
    const el = spot.current;
    if (!el) return;
    const lane = el.getBoundingClientRect();
    const left = bubbleFromLeft(lane, window.innerWidth);
    if (left !== fromLeft) setFromLeft(left);
    // the bubble's box from its wrapper, which has no transform: the bubble itself scales in, and a rect taken
    // mid-animation would be too small (it once let the bubble cover a video's corner)
    const mine = [lane, el.querySelector('.glow-says-live')?.getBoundingClientRect()].filter((r): r is DOMRect => !!r);
    const theirs = (avoid ?? []).flatMap((sel) => [...document.querySelectorAll(sel)].map((e) => e.getBoundingClientRect()));
    const hit = mine.some((m) => theirs.some((t) => overlaps(m, t)));
    if (hit !== blocked) setBlocked(hit);
  });

  // after "Ascunde-l pe Glow", the keyboard lands on "Arată-l pe Glow" (where offered)
  useEffect(() => { if (hidden && focusShow.current) { focusShow.current = false; showLink.current?.focus(); } }, [hidden]);

  const markSeen = () => { if (once) writeFlag(seenKey(once), true); };
  const close = () => { setOpen(false); markSeen(); };
  const hide = () => { markSeen(); setOpen(false); focusShow.current = true; setMascotHidden(true); };

  if (hidden && !offerShow) return null;
  const style = {
    pointerEvents: 'none',
    '--lane-w': `${laneWidth(size)}px`,
    '--strip-h': `${stripHeight(size, ground)}px`,
    '--ground': `${ground}px`,
    '--crab-top': `${ground + size + 10}px`,
    ...(pos && { left: pos.left, right: 'auto', bottom: pos.bottom }),
  } as CSSProperties;
  const cls = `glow-spot glow-spot--${place} ${fromLeft ? 'glow-from-left' : 'glow-from-right'}${beside ? ' glow-beside' : ''}${blocked ? ' is-blocked' : ''}`;

  if (hidden) {
    return (
      <div ref={spot} className={cls} style={style} data-ready={ready || undefined}>
        {ready && !blocked && (
          <button ref={showLink} type="button" className="glow-show" onClick={() => setMascotHidden(false)}>
            <img src={CRAB_PNG} alt="" width={22} height={22} />Arată-l pe Glow
          </button>
        )}
      </div>
    );
  }
  return (
    <div ref={spot} className={cls} style={style} data-ready={ready || undefined}>
      <div className="glow-crab" aria-hidden="true">
        {ready && !blocked && <Mascot mood={mood} size={size} />}
      </div>
      <div className="glow-says-live" aria-live="polite">
        {current && (
          <MascotSays line={current} step={step} total={lines.length} onNext={() => setStep((s) => s + 1)} onClose={close} onHide={hide} />
        )}
      </div>
    </div>
  );
}
