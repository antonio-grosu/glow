import { useEffect, useId, useRef, type KeyboardEvent, type ReactNode, type SyntheticEvent } from 'react';
import './components.css';

const FOCUSABLE = 'button:not(:disabled), [href], input:not(:disabled), select:not(:disabled), textarea:not(:disabled), [tabindex]:not([tabindex="-1"])';

/**
 * A modal dialog over the page. Focus moves into it when it opens and back to where it was when it closes; Escape
 * calls onClose. Give it a button in `actions` that closes it too: a phone has no Escape key.
 */
export function Dialog({ open, title, onClose, actions, children }: { open: boolean; title: string; onClose: () => void; actions?: ReactNode; children?: ReactNode }) {
  if (!open) return null;
  return <OpenDialog title={title} onClose={onClose} actions={actions}>{children}</OpenDialog>;
}

function OpenDialog({ title, onClose, actions, children }: { title: string; onClose: () => void; actions?: ReactNode; children?: ReactNode }) {
  const dialog = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const element = dialog.current!;
    const focusedBefore = document.activeElement as HTMLElement | null;
    element.showModal();
    (element.querySelector<HTMLElement>(FOCUSABLE) ?? element).focus();
    return () => focusedBefore?.focus();
  }, []);

  const onKeyDown = (event: KeyboardEvent<HTMLDialogElement>) => {
    if (event.key !== 'Escape') return;
    event.preventDefault();
    onClose();
  };
  const keepOpenUntilParentCloses = (event: SyntheticEvent<HTMLDialogElement>) => event.preventDefault();

  return (
    <dialog ref={dialog} className="ds-dialog" aria-labelledby={titleId} tabIndex={-1} onKeyDown={onKeyDown} onCancel={keepOpenUntilParentCloses}>
      <h2 id={titleId} className="ds-dialog-title">{title}</h2>
      {children && <div className="ds-dialog-body">{children}</div>}
      {actions && <div className="ds-dialog-actions">{actions}</div>}
    </dialog>
  );
}
