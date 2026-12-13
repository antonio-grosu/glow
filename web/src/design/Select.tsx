import { useId, type ComponentProps } from 'react';
import './components.css';

/** A drop-down with its visible label; the options are its children. */
export function Select({ label, id, className = '', children, ...props }: ComponentProps<'select'> & { label: string }) {
  const generatedId = useId();
  const selectId = id ?? generatedId;
  return (
    <div className={`ds-field ${className}`.trim()}>
      <label className="ds-field-label" htmlFor={selectId}>{label}</label>
      <select id={selectId} className="ds-input ds-select" {...props}>{children}</select>
    </div>
  );
}
