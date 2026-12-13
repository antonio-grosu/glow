import { useId, type ComponentProps, type ReactNode } from 'react';
import './components.css';

/** A plain panel on the surface colour, with an optional heading that also names it for screen readers. */
export function Card({ heading, className = '', children, ...props }: ComponentProps<'section'> & { heading?: ReactNode }) {
  const headingId = useId();
  return (
    <section className={`ds-card ${className}`.trim()} aria-labelledby={heading ? headingId : undefined} {...props}>
      {heading && <h2 id={headingId} className="ds-card-heading">{heading}</h2>}
      {children}
    </section>
  );
}
