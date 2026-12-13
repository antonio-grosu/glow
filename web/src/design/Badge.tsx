import type { ReactNode } from 'react';
import './components.css';

export type BadgeTone = 'neutral' | 'accent' | 'success' | 'warning' | 'error';

/** A short status label next to a title or a value. */
export function Badge({ tone = 'neutral', children }: { tone?: BadgeTone; children: ReactNode }) {
  return <span className={`ds-badge ds-badge--${tone}`}>{children}</span>;
}
