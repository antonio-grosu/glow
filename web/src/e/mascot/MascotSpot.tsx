import { useEffect, useLayoutEffect, useRef, useState, type FocusEvent } from 'react';
import { moodFor, moodWhileSpeaking, type CrabMood, type MascotLine } from '../../shared/mascot-copy';
import { Mascot, stripHeight } from './Mascot';
import { MascotSays } from './MascotSays';
import { setMascotHidden, useMascotHidden } from './prefs';
import {
  BUBBLE_ABOVE_PX, BUBBLE_BESIDE_PX, bubbleAt, bubbleFromLeft, crabSize, fitBubble, laneWidth, overlaps,
  standOn as standOnBox, type Box, type BubblePlace,
} from './spot';
import { CRAB_PNG, groundPx } from './stage';
import './mascot.css';

/** Glow comes in once the screen's own entrance animations are over (about 1.2 s on Clips and Result). */
const INTRO_MS = 1200;
/** A happy line: one hop (Celebrate is 1.8 s), then Glow stands and lets the fan read. */
const CELEBRATE_MS = 2000;

/** One way to fit Glow on a screen. MascotSpot tries a place's layouts in order and keeps the first that fits. */
export interface Layout {
  /** the crab's height in px (default: crabSize for the window) */
  size?: number;
  /** the bubble's widest, in px (default BUBBLE_ABOVE_PX above the crab, BUBBLE_BESIDE_PX beside it) */
  bubble?: number;
  /** tighter type and buttons in the bubble, so a narrow one stays short (mascot.css `[data-compact]`) */
  compact?: boolean;
}
const ONE_LAYOUT: readonly Layout[] = [{}];

export interface MascotSpotProps {
  /** which screen: its fallback corner in mascot.css (`.glow-spot--<place>`) */
  place: string;
  /** what Glow says here, one line after another; empty: Glow is just there. It may change while Glow is here
   *  (e.g. a hint added once the screen turns out empty): what the fan already moved past or closed stays so */
  lines: readonly MascotLine[];
  /** the lines are first-run tips: the × skips them ("Sari peste sfaturi") */
  tips?: boolean;
  /** the fan closed the lines or hid Glow: every line Glow had to say here, so the host can remember them */
  onSaid?: (lines: readonly MascotLine[]) => void;
  /** a CSS selector: the crab stands on the top edge of this element (its right end); else the place's corner */
  standOn?: string;
  /** CSS selectors Glow must never cover (e.g. the before/after videos): where no layout keeps clear of them,
   *  Glow stays away and no WebGL is created */
  avoid?: readonly string[];
  /** the layouts to try, in order (default: one, the crab's usual size) */
  layouts?: readonly Layout[];
  /** while Glow is hidden, show a small "Arată-l pe Glow" link in its place */
  offerShow?: boolean;
  /** the bubble beside the crab (towards the middle of the screen) instead of above it: for screens with little height */
  beside?: boolean;
  /** the fan's glow level (FE-19, 0..3): how bright the crab's sea glow shines */
  glow?: number;
}

/** What measuring found: the crab's size in the first layout that fits, or that Glow stays away. */
type Fit = { size: number } | 'away';

/** Sizes the lane for a crab `size` px tall and puts it on `at` (else the place's corner, from the CSS). */
function putLane(el: HTMLElement, size: number, at: { left: number; bottom: number } | null) {
  const ground = groundPx(size);
  const s = el.style;
  s.setProperty('--lane-w', `${laneWidth(size)}px`);
  s.setProperty('--strip-h', `${stripHeight(size)}px`);
  s.setProperty('--ground', `${ground}px`);
  s.setProperty('--crab-top', `${ground + size + 10}px`);
  s.left = at ? `${at.left}px` : '';
  s.right = at ? 'auto' : '';
  s.bottom = at ? `${at.bottom}px` : '';
}

/** Puts the bubble (relative to the lane) and points its tail at the crab. */
function putBubble(el: HTMLElement, b: BubblePlace, laneW: number, fromLeft: boolean) {
  el.style.setProperty('--bubble-x', `${b.x}px`);
  el.style.setProperty('--bubble-w', `${b.width}px`);
  el.style.setProperty('--tail-x', `${Math.round(laneW / 2 - b.x - 7)}px`);
  el.dataset.side = fromLeft ? 'left' : 'right';
}

/**
 * Tries each layout in turn: puts the lane and the bubble, measures them, and keeps the first layout that covers
 * nothing in `avoid` (the bubble may get narrower, and slide, to keep clear: spot.ts fitBubble). This runs in a layout
 * effect, before the browser paints, so the layouts tried are never seen.
 */
function settle(el: HTMLElement, o: { layouts: readonly Layout[]; standOn?: string; avoid: readonly string[]; beside: boolean }): Fit {
  const vw = window.innerWidth;
  const vh = window.innerHeight;
  const anchor = o.standOn ? document.querySelector(o.standOn)?.getBoundingClientRect() : undefined;
  const theirs: Box[] = o.avoid.flatMap((sel) => [...document.querySelectorAll(sel)].map((e) => e.getBoundingClientRect()));
  // the bubble's wrapper has no transform: the bubble itself scales in, and a box taken mid-animation would be too small
  const live = el.querySelector('.glow-says-live');
  for (const layout of o.layouts) {
    const size = layout.size ?? crabSize(vw);
    putLane(el, size, anchor && anchor.width > 0 ? standOnBox(anchor, { width: vw, height: vh }, size, groundPx(size)) : null);
    el.toggleAttribute('data-compact', !!layout.compact);
    const lane = el.getBoundingClientRect();
    if (theirs.some((t) => overlaps(lane, t))) continue;
    const opts = { beside: o.beside, fromLeft: bubbleFromLeft(lane, vw), max: layout.bubble ?? (o.beside ? BUBBLE_BESIDE_PX : BUBBLE_ABOVE_PX) };
    const hit: Box[] = [];
    let bubble: BubblePlace | null = bubbleAt(lane, vw, opts);
    while (bubble) {
      putBubble(el, bubble, lane.width, opts.fromLeft);
      const mine = live?.getBoundingClientRect();
      const now = mine ? theirs.filter((t) => overlaps(mine, t)) : [];
      if (!now.length) return { size };
      if (now.some((t) => hit.includes(t))) break;           // narrower did not clear it: try the next layout
      hit.push(...now);
      bubble = fitBubble(lane, hit, vw, opts);
    }
  }
  return 'away';
}

const sameFit = (a: Fit | null, b: Fit) => a === b || (typeof a === 'object' && a !== null && typeof b === 'object' && a.size === b.size);
const dialogOpen = () =>
  [...document.querySelectorAll('[role="dialog"], [role="alertdialog"], dialog[open]')].some((d) => d.getClientRects().length > 0);

/**
 * Glow in one place of the app: Pica's crab (Mascot) in a lane just wider than itself, with its speech bubble
 * above or beside it. MascotHost picks the place and the lines, e.g. on Clipurile mele:
 *
 *     <MascotSpot place="clips" lines={clipsScript(false)} tips onSaid={remember} standOn=".probes-legend" offerShow />
 *
 * - The lines come one after another ("Mai departe"); × or Escape closes them all, and nothing more is said here
 *   until Glow comes to the screen again. MascotHost leaves out what the fan has closed before.
 *
 * - While a line shows the crab stands (it may hop for a happy line); the lane is too narrow for it to walk away.
 * - The crab is decorative (aria-hidden); the bubble sits in an aria-live="polite" region, above the crab's tap area.
 * - Escape closes the bubble wherever the keyboard is, unless a dialog is open; when the bubble or the "Arată-l pe
 *   Glow" link goes away with the keyboard in it, the keyboard goes back where it came from.
 * - "Ascunde-l pe Glow" hides Glow everywhere (prefs.ts); hidden, no Mascot is mounted, so no WebGL is created.
 *   Nor is one before Glow is measured, or where it stays away.
 * - Reduced motion: Mascot shows a still pose; the bubble appears without animation.
 * - Never on staff screens or over the studio's agents: MascotHost places it on fan screens only (places.ts),
 *   and `avoid` keeps it off the before/after videos.
 */
export function MascotSpot({ place, lines, tips, onSaid, standOn, avoid, layouts = ONE_LAYOUT, offerShow, beside, glow }: MascotSpotProps) {
  const hidden = useMascotHidden();
  const spot = useRef<HTMLDivElement>(null);
  const showLink = useRef<HTMLButtonElement>(null);
  const focusShow = useRef(false);
  const back = useRef<HTMLElement | null>(null);
  const [ready, setReady] = useState(false);
  const [, setMeasure] = useState(0);
  const [fit, setFit] = useState<Fit | null>(null);       // null: not measured yet, so no crab (and no WebGL) yet
  const [passed, setPassed] = useState<ReadonlySet<string>>(() => new Set());   // lines moved past with "Mai departe"
  const [closed, setClosed] = useState(false);                                // × or Escape: nothing more here
  const [calm, setCalm] = useState(false);

  const size = fit !== null && fit !== 'away' ? fit.size : 0;   // 0: not measured yet, or Glow stays away
  const shown = size > 0;
  const current = ready && !closed ? lines.find((l) => !passed.has(l.id)) : undefined;
  const step = current ? lines.indexOf(current) : 0;

  // the crab's mood: what the line is about, standing while it talks; one hop for a happy line, then it stands
  const base: CrabMood = current ? moodWhileSpeaking(moodFor(current.event)) : 'walk';
  useEffect(() => {
    setCalm(false);
    if (base !== 'celebrate') return;
    const t = window.setTimeout(() => setCalm(true), CELEBRATE_MS);
    return () => window.clearTimeout(t);
  }, [base, step]);
  const mood: CrabMood = base === 'celebrate' && calm ? 'idle' : base;

  // come in after the screen's entrance
  useEffect(() => {
    const t = window.setTimeout(() => setReady(true), INTRO_MS);
    return () => window.clearTimeout(t);
  }, []);

  // measure again when the window, the anchor, what Glow avoids or the screen change size (late fonts, new content)
  const avoidKey = (avoid ?? []).join(',');
  useEffect(() => {
    if (!ready) return;
    let raf = 0;
    const again = () => { cancelAnimationFrame(raf); raf = requestAnimationFrame(() => setMeasure((n) => n + 1)); };
    const ro = new ResizeObserver(again);
    for (const sel of [standOn, ...avoidKey.split(','), 'main.e-screen']) if (sel) document.querySelectorAll(sel).forEach((e) => ro.observe(e, { box: 'border-box' }));
    window.addEventListener('resize', again);
    return () => { ro.disconnect(); cancelAnimationFrame(raf); window.removeEventListener('resize', again); };
  }, [ready, standOn, avoidKey]);

  // where Glow goes, after every render (a few boxes; only a change causes another render)
  useLayoutEffect(() => {
    const el = spot.current;
    if (!ready || !el) return;
    const next = settle(el, { layouts, standOn, avoid: avoid ?? [], beside: !!beside });
    setFit((prev) => (sameFit(prev, next) ? prev : next));
  });

  /** The keyboard goes back where it was before it came into Glow, else to the screen itself; never to the page's top. */
  const focusBack = () => {
    const to = back.current?.isConnected ? back.current : null;
    to?.focus({ preventScroll: true });
    if (to && document.activeElement === to) return;
    const screen = document.querySelector<HTMLElement>('main.e-screen');
    if (!screen) return;
    if (!screen.hasAttribute('tabindex')) { screen.tabIndex = -1; screen.dataset.glowFocus = ''; }
    screen.focus({ preventScroll: true });
  };
  /** Call before the bubble or the link goes away: with the keyboard in it, it would land on the page's top. */
  const leaving = () => { if (spot.current?.contains(document.activeElement)) focusBack(); };
  const onFocus = (e: FocusEvent) => {
    const from = e.relatedTarget;
    if (from instanceof HTMLElement && !spot.current?.contains(from)) back.current = from;
  };

  const close = () => { leaving(); setClosed(true); onSaid?.(lines); };
  const hide = () => {
    if (offerShow) focusShow.current = !!spot.current?.contains(document.activeElement);   // then onto "Arată-l pe Glow"
    else leaving();
    setClosed(true);
    onSaid?.(lines);
    setMascotHidden(true);
  };
  const next = () => { if (current) setPassed((p) => new Set(p).add(current.id)); };
  const show = () => { leaving(); setMascotHidden(false); };

  // after "Ascunde-l pe Glow", the keyboard lands on "Arată-l pe Glow" (where offered and Glow fits)
  useEffect(() => {
    if (!hidden || !focusShow.current) return;
    focusShow.current = false;
    if (showLink.current) showLink.current.focus(); else focusBack();
  });

  // Escape closes the bubble wherever the keyboard is, unless something else took it or a dialog is open
  const closeNow = useRef(close);
  closeNow.current = close;
  const speaking = !!current && shown && !hidden;
  useEffect(() => {
    if (!speaking) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== 'Escape' || e.defaultPrevented || dialogOpen()) return;
      e.preventDefault();
      closeNow.current();
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [speaking]);

  if (hidden && !offerShow) return null;
  const cls = `glow-spot glow-spot--${place}${beside ? ' glow-beside' : ''}${shown ? '' : ' is-blocked'}`;

  // geometry (CSS variables, left / bottom, data-side, data-compact) is set by settle(), not by React
  if (hidden) {
    return (
      <div ref={spot} className={cls} style={{ pointerEvents: 'none' }} data-ready={ready || undefined} onFocus={onFocus}>
        {shown && (
          <button ref={showLink} type="button" className="glow-show" onClick={show}>
            <img src={CRAB_PNG} alt="" width={22} height={22} />Arată-l pe Glow
          </button>
        )}
      </div>
    );
  }
  return (
    <div ref={spot} className={cls} style={{ pointerEvents: 'none' }} data-ready={ready || undefined} onFocus={onFocus}>
      <div className="glow-crab" aria-hidden="true">
        {shown && <Mascot mood={mood} size={size} glow={glow} />}
      </div>
      <div className="glow-says-live" aria-live="polite">
        {current && (
          <MascotSays line={current} step={step} total={lines.length} tips={tips} onNext={next} onClose={close} onHide={hide} />
        )}
      </div>
    </div>
  );
}
