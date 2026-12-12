import { useEffect, useRef, useState, type FormEvent } from 'react';
import { LINK_SENT, requestResetLink } from '../../shared/passwordReset';
import './reset.css';

/** "Am uitat parola": an email, then always the same confirmation (US-18 AC1), so the form never tells who has an
 * account. Used in the sign-in card and on the reset screen when a link has expired. */
export function ForgotPassword({ initialEmail = '', onBack }: { initialEmail?: string; onBack: (email: string) => void }) {
  const [email, setEmail] = useState(initialEmail);
  const [sent, setSent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const emailInput = useRef<HTMLInputElement>(null);
  const confirmation = useRef<HTMLParagraphElement>(null);
  useEffect(() => { (sent ? confirmation : emailInput).current?.focus(); }, [sent]);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (busy || !email.trim()) return;
    setBusy(true);
    setProblem(null);
    const outcome = await requestResetLink(email);
    setBusy(false);
    if (outcome.kind === 'sent') setSent(true);
    else setProblem(outcome.text);
  };

  if (sent) {
    return (
      <div className="login-form reset-done">
        <h2 className="reset-h">Verifică-ți emailul</h2>
        <p className="reset-sent" ref={confirmation} tabIndex={-1} role="status">{LINK_SENT}</p>
        <p className="reset-note">Linkul merge o singură dată, timp de 30 de minute. Nu l-ai primit? Uită-te și în Spam.</p>
        <button type="button" className="btn" onClick={() => onBack(email)}>Înapoi la intrare</button>
        <button type="button" className="lnk" onClick={() => setSent(false)}>Trimite din nou</button>
      </div>
    );
  }
  return (
    <form className="login-form reset-form" onSubmit={submit} noValidate>
      <h2 className="reset-h">Am uitat parola</h2>
      <p className="reset-note">Scrie emailul contului tău GLOW și îți trimitem un link pentru o parolă nouă.</p>
      <label className="lbl" htmlFor="forgot-email">Email</label>
      <div className="field plain">
        <input id="forgot-email" ref={emailInput} name="email" type="email" inputMode="email" autoComplete="email" placeholder="nume@exemplu.ro" value={email} onChange={(e) => { setProblem(null); setEmail(e.target.value); }} />
      </div>
      {problem && <p className="login-error" role="alert">{problem}</p>}
      <button className="btn" type="submit" disabled={busy || !email.trim()}>{busy ? 'Se trimite…' : 'Trimite linkul'}</button>
      <button type="button" className="lnk" onClick={() => onBack(email)}>Înapoi la intrare</button>
    </form>
  );
}
