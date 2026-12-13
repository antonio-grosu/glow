import type { ReactNode } from 'react';
import './components.css';

/** What a list or a screen shows when it has nothing yet (or could not load): a title, a line of text, one action. */
export function EmptyState({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) {
  return (
    <div className="ds-empty">
      <p className="ds-empty-title">{title}</p>
      {children && <p className="ds-empty-text">{children}</p>}
      {action && <div className="ds-empty-action">{action}</div>}
    </div>
  );
}
