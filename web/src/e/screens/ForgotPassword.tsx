import { useEffect, useRef, useState, type FormEvent } from 'react';
import { LINK_SENT, requestResetLink } from '../../shared/passwordReset';
import './reset.css';

/** "Am uitat parola": an email, then always the same confirmation (US-18 AC1), so the form never tells who has an
 * account. "Trimite din nou" asks again (the server sends at most 3 links an hour, with the same answer). Used in the
 * sign-in card and on the reset screen when a link has expired. */
export function ForgotPassword({ initialEmail = '', onBack }: { initialEmail?: string; onBack: (email: string) => void }) {
  const [email, setEmail] = useState(initialEmail);
  const [sends, setSends] = useState(0);   // requests the server accepted; 0 shows the form
  const [busy, setBusy] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const emailInput = useRef<HTMLInputElement>(null);
  const confirmation = useRef<HTMLParagraphElement>(null);
  const sent = sends > 0;
  useEffect(() => { (sent ? confirmation : emailInput).current?.focus(); }, [sent, sends]);

  const send = async () => {
    if (busy || !email.trim()) return;
    setBusy(true);
    setProblem(null);
    const outcome = await requestResetLink(email);
    setBusy(false);
    if (outcome.kind === 'sent') setSends((n) => n + 1);
    else setProblem(outcome.text);
  };
  const submit = (e: FormEvent) => { e.preventDefault(); void send(); };
  const alert = problem && <p className="login-error" role="alert">{problem}</p>;

  if (sent) {
    return (
      <div className="login-form reset-done">
        <h2 className="reset-h">Verifică-ți emailul</h2>
        <p className="reset-sent" ref={confirmation} tabIndex={-1} role="status">{LINK_SENT}</p>
        <p className="reset-note">{sends > 1 ? 'Am cerut din nou. ' : ''}Linkul merge o singură dată, timp de 30 de minute. Nu l-ai primit? Uită-te și în Spam.</p>
        {alert}
        <button type="button" className="btn" onClick={() => onBack(email)}>Înapoi la intrare</button>
        <div className="reset-links">
          <button type="button" className="lnk" disabled={busy} onClick={() => void send()}>{busy ? 'Se trimite…' : 'Trimite din nou'}</button>
          <button type="button" className="lnk" onClick={() => { setSends(0); setProblem(null); }}>Schimbă emailul</button>
        </div>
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
      {alert}
      <button className="btn" type="submit" disabled={busy || !email.trim()}>{busy ? 'Se trimite…' : 'Trimite linkul'}</button>
      <button type="button" className="lnk" onClick={() => onBack(email)}>Înapoi la intrare</button>
    </form>
  );
}
