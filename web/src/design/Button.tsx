import type { ComponentProps } from 'react';
import './components.css';

export type ButtonVariant = 'primary' | 'secondary' | 'quiet';

/** A button: `primary` for the one main action of a screen, `secondary` for the others, `quiet` for low-key ones. */
export function Button({ variant = 'primary', type = 'button', className = '', ...props }: ComponentProps<'button'> & { variant?: ButtonVariant }) {
  return <button type={type} className={`ds-button ds-button--${variant} ${className}`.trim()} {...props} />;
}
