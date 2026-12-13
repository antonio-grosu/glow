import { useEffect, useRef, useState, type FormEvent } from 'react';
import { useUniverse, Hud } from '../App';
import { setState, useStore } from '../../shared/store';
import { AGENTS, FESTIVAL, type FestivalId } from '../../shared/data';
import { ApiError } from '../../shared/api';
import { enterDemo, looksLikeEmail, MAX_DISPLAY_NAME_CHARS, minutesToWait, passwordRules, signIn, signUp, type User } from '../../shared/auth';
import { errorCopy } from '../../shared/errors';
import { ForgotPassword } from './ForgotPassword';
import { takeEmailForSignIn } from '../../shared/passwordReset';
import { TERMS_HINT_ID, TermsConsent, useTerms } from './Terms';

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

/** The intro dive lasts 3.8 s at full frame rate (universe.ts); slower machines take longer. */
const INTRO_FALLBACK_MS = 9000;
const prefersReducedMotion = () => window.matchMedia?.('(prefers-reduced-motion: reduce)').matches ?? false;

/** Sign-in: a cinematic dive into the GLOW universe, then the panels. Pick your festival by clicking its planet. */
export function Login() {
  const uni = useUniverse();
  const festival = useStore((s) => s.festival);
  const demo = useStore((s) => s.demo);
  const [leaving, setLeaving] = useState(false);
  const [tick, setTick] = useState(0);
  // The panels wait until the intro's dive has landed, so nothing covers it. With reduced motion there is no dive.
  const [ready, setReady] = useState(() => prefersReducedMotion());

  useEffect(() => {
    if (!uni) return;
    if (!prefersReducedMotion()) {
      uni.onIntroEnd = () => setReady(true);
      uni.playIntro();
    }
    uni.onBodyClick = (id) => { const f: FestivalId = id === 'beachplease' ? 'beachplease' : id === 'nibiru' ? 'galaxia' : (id as FestivalId); setState({ festival: f }); uni.pulse(0.8); };
    // never leave the fan without a way in: if the scene stops drawing (a lost WebGL context), show the panels anyway
    const fallback = window.setTimeout(() => setReady(true), INTRO_FALLBACK_MS);
    return () => { uni.onBodyClick = null; uni.onIntroEnd = null; window.clearTimeout(fallback); };
  }, [uni]);
  useEffect(() => { const id = setInterval(() => setTick((t) => t + 1), 2800); return () => clearInterval(id); }, []);

  const land = (enter: () => void) => { setLeaving(true); uni?.pulse(1.4); setTimeout(enter, 850); };
  const agents = AGENTS.filter((a) => a.id !== 'glow');
  const line = agents[tick % agents.length];
  const f = FESTIVAL[festival];

  return (
    <div className={`login ${ready ? 'ready' : ''} ${leaving ? 'leaving' : ''}`}>
      <div className="login-title">
        <span className="kicker">HACKSTAGE 2026 · Fans &amp; Audience</span>
        <h1 className="title-xl" aria-label="GLOW">{'GLOW'.split('').map((c, i) => <span key={i} style={{ animationDelay: `${0.2 + i * 0.09}s` }}>{c}</span>)}</h1>
        <p className="lede">Un univers în care fiecare festival e o planetă, iar fiecare clip de-al tău devine <em>montat ca de festival</em>, cu emoția ta.</p>
      </div>

      <div className="pick-hint">
        <span className="kicker">Alege-ți planeta</span>
        <p>Atinge <b className="t-bp">Beach, Please!</b> sau <b className="t-nb">NIBIRU</b> pe hartă. Acum: <b>{f.family === 'NIBIRU' ? `NIBIRU · ${f.name}` : f.name}</b></p>
      </div>

      <Hud title={demo ? 'Mod demo · simulat' : 'Acces'} code={`RO · ${new Date(2027, 6, 10).getFullYear()}`} className="login-card">
        <div className="agent-tick" key={tick}><i style={{ background: line.color, color: line.color }} /><b>{line.name}</b><span>{line.ambient[tick % line.ambient.length]}</span></div>
        {demo ? <DemoEntry onEnter={() => land(enterDemo)} /> : <AccountForm shown={ready} leaving={leaving} onSignedIn={(user) => land(() => setState({ user }))} />}
      </Hud>

      <footer className="login-foot">
        <span>Fără recunoaștere facială</span><i /><span>Sunetul tău rămâne al tău — nimic fals</span><i /><span>9 festivaluri · 8 agenți</span>
      </footer>
    </div>
  );
}

function DemoEntry({ onEnter }: { onEnter: () => void }) {
  return (
    <div className="login-form">
      <p className="login-demo">Serverul GLOW nu răspunde, așa că intri în <b>modul demo</b>: fără cont real, cu clipuri și date simulate.</p>
      <button className="btn" onClick={onEnter}>Intră în demo</button>
    </div>
  );
}

function AccountForm({ shown, leaving, onSignedIn }: { shown: boolean; leaving: boolean; onSignedIn: (user: User) => void }) {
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
  // the email field takes the keyboard as the panel comes in, after the intro (a hidden field cannot take focus)
  useEffect(() => { if (!shown) return; const id = setTimeout(() => emailInput.current?.focus(), 400); return () => clearTimeout(id); }, [shown]);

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
      <div className="skin login-modes" role="tablist" aria-label="Cont">
        <button type="button" role="tab" aria-selected={!signup} onClick={() => switchTo('signin')}>Intră</button>
        <button type="button" role="tab" aria-selected={signup} onClick={() => switchTo('signup')}>Creează cont</button>
      </div>
      <label className="lbl" htmlFor="login-email">Email</label>
      <div className="field plain">
        <input id="login-email" ref={emailInput} name="email" type="email" inputMode="email" autoComplete="email" placeholder="nume@exemplu.ro" value={email} onChange={(e) => edit(() => setEmail(e.target.value))} />
      </div>
      <label className="lbl" htmlFor="login-password">Parola</label>
      <div className="field plain">
        <input id="login-password" name="password" type={showPassword ? 'text' : 'password'} autoComplete={signup ? 'new-password' : 'current-password'} value={password} onChange={(e) => edit(() => setPassword(e.target.value))} />
        <button type="button" className="pw-toggle" aria-pressed={showPassword} aria-controls="login-password" onClick={() => setShowPassword((s) => !s)}>{showPassword ? 'Ascunde' : 'Arată'}</button>
      </div>
      {!signup && <button type="button" className="lnk reset-forgot" onClick={() => switchTo('forgot')}>Am uitat parola</button>}
      {signup && (
        <>
          <ul className="pw-rules" aria-live="polite">
            {rules.map((r) => <li key={r.text} className={r.ok ? 'ok' : ''}><span aria-hidden="true">{r.ok ? '✓' : '·'}</span> {r.text}{r.ok ? '' : ' (încă nu)'}</li>)}
            <li><span aria-hidden="true">·</span> nu una dintre cele mai folosite parole</li>
          </ul>
          <label className="lbl" htmlFor="login-name">Nume afișat (opțional)</label>
          <div className="field plain">
            <input id="login-name" name="nickname" autoComplete="nickname" maxLength={MAX_DISPLAY_NAME_CHARS} value={name} onChange={(e) => edit(() => setName(e.target.value))} />
          </div>
          <TermsConsent state={terms} agreed={agreed} onAgree={(on) => edit(() => setAgreedVersion(on ? terms.terms?.version ?? null : null))} />
        </>
      )}
      {waitS > 0 && <p className="login-error" role="alert">Prea multe încercări · încearcă peste {minutesToWait(waitS)} min</p>}
      {problem && (
        <p className="login-error" role="alert">
          {problem.text}
          {problem.offerSignIn && <> <button type="button" className="lnk" onClick={() => switchTo('signin')}>Intră în cont</button></>}
        </p>
      )}
      <button className="btn" type="submit" disabled={!ready || busy || waitS > 0} aria-describedby={signup && terms.terms && !agreed ? TERMS_HINT_ID : undefined}>{leaving ? 'Aterizezi…' : busy ? 'Se verifică…' : signup ? 'Creează cont' : 'Intră în univers'}</button>
      <div className="or"><span>sau</span></div>
      <div className="duo">
        <button type="button" className="btn-o" disabled>Apple · în curând</button>
        <button type="button" className="btn-o" disabled>Google · în curând</button>
      </div>
      {!signup && <a className="lnk terms-link" href="#/terms" target="_blank" rel="noopener">Termenii GLOW (tab nou)</a>}
    </form>
  );
}
