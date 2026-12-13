import type { ComponentProps, ReactNode } from 'react';
import './components.css';

/**
 * A compact table with an optional caption. It scrolls sideways on its own when it is wider than the screen. Give number
 * cells `className="ds-num"`: they align right in tabular figures.
 */
export function Table({ caption, className = '', children, ...props }: ComponentProps<'table'> & { caption?: ReactNode }) {
  return (
    <div className="ds-table-scroll">
      <table className={`ds-table ${className}`.trim()} {...props}>
        {caption && <caption>{caption}</caption>}
        {children}
      </table>
    </div>
  );
}
