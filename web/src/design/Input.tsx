import { useId, type ComponentProps } from 'react';
import './components.css';

/** A text field with its visible label, an optional hint and an optional error (which marks the field invalid). */
export function Input({ label, hint, error, id, className = '', ...props }: ComponentProps<'input'> & { label: string; hint?: string; error?: string }) {
  const generatedId = useId();
  const inputId = id ?? generatedId;
  const hintId = `${inputId}-hint`;
  const errorId = `${inputId}-error`;
  const describedBy = [hint && hintId, error && errorId].filter(Boolean).join(' ') || undefined;
  return (
    <div className={`ds-field ${className}`.trim()}>
      <label className="ds-field-label" htmlFor={inputId}>{label}</label>
      <input id={inputId} className="ds-input" aria-invalid={error ? true : undefined} aria-describedby={describedBy} {...props} />
      {hint && <p id={hintId} className="ds-field-hint">{hint}</p>}
      {error && <p id={errorId} className="ds-field-error">{error}</p>}
    </div>
  );
}
