import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useUniverse, SkinSwitch } from '../App';
import { setState, useStore } from '../../shared/store';
import { FESTIVAL, type FestivalId } from '../../shared/data';
import { ApiError } from '../../shared/api';
import { enterDemo, looksLikeEmail, MAX_DISPLAY_NAME_CHARS, minutesToWait, passwordRules, signIn, signUp, type User } from '../../shared/auth';
import { errorCopy } from '../../shared/errors';
import { ForgotPassword } from './ForgotPassword';
import { takeEmailForSignIn } from '../../shared/passwordReset';
import { TERMS_HINT_ID, TermsConsent, useTerms } from './Terms';

import { Card } from '../../design/Card';
import { Button } from '../../design/Button';
import { Input } from '../../design/Input';
import { Tabs } from '../../design/Tabs';
import { SimulatedBadge } from '../../design/SimulatedBadge';

type Mode = 'signin' | 'signup' | 'forgot';
type Problem = { text: string; offerSignIn: boolean };

function useSecondsLeft(until: number | null): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!until) return;
    setNow(Date.now());
    const id = window.setInterval(() => setNow(Date.now()), 1000);
    return () => window.clearInterval(id);
  }, [until]);
  return until ? Math.max(0, Math.ceil((until - now) / 1000)) : 0;
}

/** Sign-in: a cinematic dive into the GLOW universe. Pick your festival by clicking its planet. */
export function Login() {
  const uni = useUniverse();
  const festival = useStore((s) => s.festival);
  const demo = useStore((s) => s.demo);
  const [leaving, setLeaving] = useState(false);

  useEffect(() => {
    if (!uni) return;
    uni.playIntro();
    uni.onBodyClick = (id) => { const f: FestivalId = id === 'beachplease' ? 'beachplease' : id === 'nibiru' ? 'galaxia' : (id as FestivalId); setState({ festival: f }); uni.pulse(0.8); };
    return () => { uni.onBodyClick = null; };
  }, [uni]);

  const land = (enter: () => void) => { setLeaving(true); uni?.pulse(1.4); setTimeout(enter, 850); };
  const f = FESTIVAL[festival];

  return (
    <div className={`login ${leaving ? 'leaving' : ''}`}>
      <div className="login-title">
        <p className="kicker">Video de festival, cu emoția ta</p>
        <h1 className="title-xl">GLOW</h1>
        <p className="lede">Transformă filmarea ta într-un clip montat ca de festival. Sunetul și reacțiile rămân ale tale.</p>
      </div>

      <div className="pick-hint">
        <p>Alege festivalul</p>
        <SkinSwitch />
        <p>{f.family === 'NIBIRU' ? `NIBIRU · ${f.name}` : f.name}</p>
      </div>
      <Card heading={demo ? 'Încearcă GLOW' : 'Contul tău'} className="login-card">
        {demo && <SimulatedBadge />}
        {demo ? <DemoEntry onEnter={() => land(enterDemo)} /> : <AccountForm leaving={leaving} onSignedIn={(user) => land(() => setState({ user }))} />}
      </Card>

      <footer className="login-foot">
        <span>Fără recunoaștere facială</span><i /><span>Sunetul tău, fără reacții inventate</span>
        {/* the agents' lines floating in the universe behind (data.ts ambient) are demo data: one badge for all of them */}
        <i className="ambient-sim" /><span className="ambient-sim">Rândurile agenților din fundal <SimulatedBadge /></span>
      </footer>
    </div>
  );
}

function DemoEntry({ onEnter }: { onEnter: () => void }) {
  return (
    <div className="login-form">
      <p className="login-demo">Serverul GLOW nu răspunde, așa că intri în <b>modul demo</b>: fără cont real, cu clipuri și date simulate.</p>
      <Button  onClick={onEnter}>Intră în demo</Button>
    </div>
  );
}

function AccountForm({ leaving, onSignedIn }: { leaving: boolean; onSignedIn: (user: User) => void }) {
  const [mode, setMode] = useState<Mode>('signin');
  const [email, setEmail] = useState(takeEmailForSignIn);
  const [password, setPassword] = useState('');
  const [name, setName] = useState('');
  const [showPassword, setShowPassword] = useState(false);
  const [agreedVersion, setAgreedVersion] = useState<string | null>(null);   // the terms version the fan ticked
  const terms = useTerms(mode === 'signup');
  const agreed = !!terms.terms && agreedVersion === terms.terms.version;   // another version on screen: not ticked
  const [problem, setProblem] = useState<Problem | null>(null);
  const [busy, setBusy] = useState(false);
  const [lock, setLock] = useState<{ mode: Mode; email: string; until: number } | null>(null);
  const lockLeftS = useSecondsLeft(lock?.until ?? null);
  const emailInput = useRef<HTMLInputElement>(null);
  useEffect(() => { const id = setTimeout(() => emailInput.current?.focus(), 1800); return () => clearTimeout(id); }, []);

  const signup = mode === 'signup';
  const waitS = lock?.mode === mode && (signup || lock.email === email.trim().toLowerCase()) ? lockLeftS : 0;
  const rules = passwordRules(password);
  const ready = looksLikeEmail(email) && password.length > 0 && (!signup || (rules.every((r) => r.ok) && agreed));

  const edit = (apply: () => void) => { setProblem(null); apply(); };
  const switchTo = (next: Mode) => { setMode(next); setProblem(null); setShowPassword(false); setAgreedVersion(null); };

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!ready || busy || waitS > 0) return;
    setBusy(true);
    setProblem(null);
    try {
      onSignedIn(signup ? await signUp(email, password, name, agreedVersion as string) : await signIn(email, password));
    } catch (error) {
      setBusy(false);
      if (error instanceof ApiError && error.code === 'too_many_attempts') {
        setLock({ mode, email: email.trim().toLowerCase(), until: Date.now() + Number(error.extra.retry_after_s ?? 60) * 1000 });
        return;
      }
      if (error instanceof ApiError && error.code === 'not_current_version') { setAgreedVersion(null); terms.reload(); }
      setProblem({ text: errorCopy(error), offerSignIn: error instanceof ApiError && error.code === 'email_taken' });
    }
  };

  if (mode === 'forgot') return <ForgotPassword initialEmail={email} onBack={(typed) => { setEmail(typed); switchTo('signin'); setTimeout(() => emailInput.current?.focus()); }} />;

  return (
    <form className="login-form" onSubmit={submit} noValidate>
      <Tabs label="Cont" tabs={[{ id: 'signin', label: 'Intră' }, { id: 'signup', label: 'Creează cont' }]} selected={mode} onSelect={switchTo}>
      <Input label="Email" id="login-email" ref={emailInput} name="email" type="email" inputMode="email" autoComplete="email" placeholder="nume@exemplu.ro" value={email} onChange={(e) => edit(() => setEmail(e.target.value))} />
      <div className="password-field">
        <Input label="Parola" id="login-password" name="password" type={showPassword ? 'text' : 'password'} autoComplete={signup ? 'new-password' : 'current-password'} value={password} onChange={(e) => edit(() => setPassword(e.target.value))} />
        <Button variant="quiet" aria-pressed={showPassword} aria-controls="login-password" onClick={() => setShowPassword((s) => !s)}>{showPassword ? 'Ascunde' : 'Arată'}</Button>
      </div>
      {!signup && <Button type="button" variant="quiet" className="reset-forgot" onClick={() => switchTo('forgot')}>Am uitat parola</Button>}
      {signup && (
        <>
          <ul className="pw-rules" aria-live="polite">
            {rules.map((r) => <li key={r.text} className={r.ok ? 'ok' : ''}><span aria-hidden="true">{r.ok ? '✓' : '·'}</span> {r.text}{r.ok ? '' : ' (încă nu)'}</li>)}
            <li><span aria-hidden="true">·</span> nu una dintre cele mai folosite parole</li>
          </ul>
          <Input label="Nume afișat (opțional)" id="login-name" name="nickname" autoComplete="nickname" maxLength={MAX_DISPLAY_NAME_CHARS} value={name} onChange={(e) => edit(() => setName(e.target.value))} />
          <TermsConsent state={terms} agreed={agreed} onAgree={(on) => edit(() => setAgreedVersion(on ? terms.terms?.version ?? null : null))} />
        </>
      )}
      {waitS > 0 && <p className="login-error" role="alert">Prea multe încercări · încearcă peste {minutesToWait(waitS)} min</p>}
      {problem && (
        <p className="login-error" role="alert">
          {problem.text}
          {problem.offerSignIn && <> <Button type="button" variant="quiet" onClick={() => switchTo('signin')}>Intră în cont</Button></>}
        </p>
      )}
      <Button  type="submit" disabled={!ready || busy || waitS > 0} aria-describedby={signup && terms.terms && !agreed ? TERMS_HINT_ID : undefined}>{leaving ? 'Se deschide…' : busy ? 'Se verifică…' : signup ? 'Creează cont' : 'Intră în cont'}</Button>
      <div className="or"><span>sau</span></div>
      <div className="duo">
        <Button type="button" variant="secondary" disabled>Apple · în curând</Button>
        <Button type="button" variant="secondary" disabled>Google · în curând</Button>
      </div>
      {!signup && <a className="lnk terms-link" href="#/terms" target="_blank" rel="noopener">Termenii GLOW (tab nou)</a>}
      </Tabs>
    </form>
  );
}
