import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useUniverse, Hud } from '../App';
import { setState, useStore } from '../../shared/store';
import { homeAfterReset, passwordRules, restoreSession, type User } from '../../shared/auth';
import { codeCopy } from '../../shared/errors';
import { confirmReset, handEmailToSignIn } from '../../shared/passwordReset';
import { ForgotPassword } from './ForgotPassword';
import { go } from '../../shared/router';
import './reset.css';

type View = 'password' | 'expired' | 'request';
const TITLE: Record<View, string> = { password: 'Parolă nouă', expired: 'Link expirat', request: 'Link nou' };
const LEDE: Record<View, string> = {
  password: 'O parolă nouă închide toate celelalte sesiuni ale contului și te conectează direct.',
  expired: 'Contul tău e în siguranță. Cere un link nou și alegi parola de acolo.',
  request: 'Îți trimitem pe email un link cu care alegi o parolă nouă.',
};

/** #/reset/<token>, the link from the reset email (US-18): a new password, then the fan is signed in and lands on
 * their clips (staff on their home). It works signed in too: the reset signs this browser in to the link's account.
 * An expired or used link offers a new one. Without a token: ask for a link. While the server cannot be reached
 * (demo mode) the form is hidden, as on the sign-in screen, until a new check finds the server. */
export function ResetPassword({ token }: { token?: string }) {
  const uni = useUniverse();
  const demo = useStore((s) => s.demo);
  const [view, setView] = useState<View>(token ? 'password' : 'request');
  const [leaving, setLeaving] = useState(false);
  const land = (user: User) => {
    setLeaving(true);
    uni?.pulse(1.4);
    setTimeout(() => { setState({ user, demo: false }); go(homeAfterReset(user.role)); }, 850);
  };

  return (
    <div className={`reset ${leaving ? 'leaving' : ''}`}>
      <div className="reset-title">
        <span className="kicker">GLOW · contul tău</span>
        <h1 className="title-l">{TITLE[view]}</h1>
        <p>{LEDE[view]}</p>
      </div>
      <Hud title="Resetare parolă" code="RO · 2027" className="reset-card">
        {demo && <ServerDown />}
        {!demo && view === 'password' && <NewPassword token={token ?? ''} leaving={leaving} onSignedIn={land} onExpired={() => setView('expired')} />}
        {!demo && view === 'expired' && <Expired onRequest={() => setView('request')} />}
        {!demo && view === 'request' && <ForgotPassword onBack={(email) => { handEmailToSignIn(email); go('/login'); }} />}
      </Hud>
    </div>
  );
}

function ServerDown() {
  const [busy, setBusy] = useState(false);
  const retry = async () => { setBusy(true); await restoreSession(); setBusy(false); };
  return (
    <div className="login-form">
      <p className="login-demo" role="status">Serverul GLOW nu răspunde acum, așa că linkul nu poate fi folosit încă. Rămâne valabil 30 de minute de la trimitere.</p>
      <button type="button" className="btn" disabled={busy} onClick={retry}>{busy ? 'Se verifică…' : 'Încearcă din nou'}</button>
      <a className="lnk" href="#/login">Înapoi la intrare</a>
    </div>
  );
}

function NewPassword({ token, leaving, onSignedIn, onExpired }: { token: string; leaving: boolean; onSignedIn: (user: User) => void; onExpired: () => void }) {
  const signedIn = useStore((s) => s.user);
  const [password, setPassword] = useState('');
  const [show, setShow] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const input = useRef<HTMLInputElement>(null);
  useEffect(() => { input.current?.focus(); }, []);
  const rules = passwordRules(password);
  const ready = rules.every((r) => r.ok);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || busy) return;
    setBusy(true);
    setProblem(null);
    const outcome = await confirmReset(token, password);
    if (outcome.kind === 'signed_in') return onSignedIn(outcome.user);
    setBusy(false);
    if (outcome.kind === 'expired') onExpired();
    else setProblem(outcome.text);
  };

  return (
    <form className="login-form" onSubmit={submit} noValidate>
      <p className="reset-note">Alege o parolă nouă pentru contul tău GLOW.</p>
      {signedIn && <p className="reset-note">Acum ești conectat ca <b>{signedIn.display_name ?? signedIn.email_masked}</b>. Parola nouă e pentru contul care a cerut linkul, iar după salvare intri în contul acela.</p>}
      <label className="lbl" htmlFor="reset-password">Parola nouă</label>
      <div className="field plain">
        <input id="reset-password" ref={input} name="new-password" type={show ? 'text' : 'password'} autoComplete="new-password" value={password} onChange={(e) => { setProblem(null); setPassword(e.target.value); }} />
        <button type="button" className="pw-toggle" aria-pressed={show} aria-controls="reset-password" onClick={() => setShow((s) => !s)}>{show ? 'Ascunde' : 'Arată'}</button>
      </div>
      <ul className="pw-rules" aria-live="polite">
        {rules.map((r) => <li key={r.text} className={r.ok ? 'ok' : ''}><span aria-hidden="true">{r.ok ? '✓' : '·'}</span> {r.text}{r.ok ? '' : ' (încă nu)'}</li>)}
        <li><span aria-hidden="true">·</span> nu una dintre cele mai folosite parole</li>
      </ul>
      {problem && <p className="login-error" role="alert">{problem}</p>}
      <button className="btn" type="submit" disabled={!ready || busy}>{leaving ? 'Aterizezi…' : busy ? 'Se salvează…' : 'Salvează și intră'}</button>
      <a className="lnk" href="#/login">Înapoi la intrare</a>
    </form>
  );
}

function Expired({ onRequest }: { onRequest: () => void }) {
  const action = useRef<HTMLButtonElement>(null);
  useEffect(() => { action.current?.focus(); }, []);
  return (
    <div className="login-form">
      <p className="reset-expired" role="alert">{codeCopy('reset_link_expired')}</p>
      <p className="reset-note">Un link de resetare merge o singură dată, timp de 30 de minute. Cere unul nou și îl primești pe email.</p>
      <button type="button" className="btn" ref={action} onClick={onRequest}>Cere alt link</button>
      <a className="lnk" href="#/login">Înapoi la intrare</a>
    </div>
  );
}
