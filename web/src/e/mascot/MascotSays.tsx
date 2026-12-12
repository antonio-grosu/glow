import type { KeyboardEvent } from 'react';
import type { MascotLine } from '../../shared/mascot-copy';

export interface MascotSaysProps {
  line: MascotLine;
  /** this line's place in what Glow says here (0-based), and how many lines there are */
  step: number;
  total: number;
  onNext: () => void;
  /** the × (and Escape): closes the bubble, skipping the lines that are left */
  onClose: () => void;
  /** "Ascunde-l pe Glow" */
  onHide: () => void;
}

/**
 * Glow's speech bubble: one line, with a visible "simulat" label when it talks about simulated numbers, the step
 * ("2 din 3") as text, a keyboard-reachable × and "Ascunde-l pe Glow". MascotSpot puts it inside an aria-live
 * region next to the crab, so screen readers hear each line; the crab itself is decorative and aria-hidden.
 */
export function MascotSays({ line, step, total, onNext, onClose, onHide }: MascotSaysProps) {
  const last = step >= total - 1;
  const close = total > 1 && !last ? 'Sari peste sfaturi' : 'Închide';
  const onKeyDown = (e: KeyboardEvent) => { if (e.key === 'Escape') { e.stopPropagation(); onClose(); } };
  return (
    <div className="glow-says" data-sim={line.simulated ? '1' : undefined} onKeyDown={onKeyDown}>
      <div className="glow-says-head">
        <b className="glow-name">Glow</b>
        {line.simulated && <span className="glow-sim">simulat</span>}
        {total > 1 && <span className="glow-step">{step + 1} din {total}</span>}
        <button type="button" className="glow-x" onClick={onClose} aria-label={close} title={close}>
          <svg viewBox="0 0 12 12" width="12" height="12" aria-hidden="true"><path d="M2 2l8 8M10 2l-8 8" stroke="currentColor" strokeWidth="1.6" strokeLinecap="round" /></svg>
        </button>
      </div>
      <p className="glow-line">{line.text}</p>
      <div className="glow-says-foot">
        <button type="button" className="glow-hide" onClick={onHide}>Ascunde-l pe Glow</button>
        {total > 1 && <button type="button" className="glow-next" onClick={last ? onClose : onNext}>{last ? 'Am înțeles' : 'Mai departe'}</button>}
      </div>
    </div>
  );
}
