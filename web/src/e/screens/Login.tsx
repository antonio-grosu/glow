import { useEffect, useRef, useState } from 'react';
import { useUniverse, Hud } from '../App';
import { setState, useStore } from '../../shared/store';
import { go } from '../../shared/router';
import { AGENTS, FESTIVAL, type FestivalId } from '../../shared/data';

/** Sign-in: a cinematic dive into the GLOW universe. Pick your festival by clicking its planet. */
export function Login() {
  const uni = useUniverse();
  const festival = useStore((s) => s.festival);
  const [step, setStep] = useState<'phone' | 'code' | 'in'>('phone');
  const [phone, setPhone] = useState('');
  const [code, setCode] = useState('');
  const [tick, setTick] = useState(0);
  const input = useRef<HTMLInputElement>(null);

  useEffect(() => {
    if (!uni) return;
    uni.playIntro();
    uni.onBodyClick = (id) => { const f: FestivalId = id === 'beachplease' ? 'beachplease' : id === 'nibiru' ? 'galaxia' : (id as FestivalId); setState({ festival: f }); uni.pulse(0.8); };
    return () => { uni.onBodyClick = null; };
  }, [uni]);
  useEffect(() => { const id = setInterval(() => setTick((t) => t + 1), 2800); return () => clearInterval(id); }, []);
  useEffect(() => { const id = setTimeout(() => input.current?.focus(), 1800); return () => clearTimeout(id); }, [step]);
  useEffect(() => {
    if (step !== 'code') return;
    let i = 0;
    const id = setInterval(() => { i++; setCode('2027'.slice(0, i)); uni?.pulse(0.3); if (i >= 4) clearInterval(id); }, 260);
    return () => clearInterval(id);
  }, [step, uni]);

  const enter = () => { setStep('in'); uni?.pulse(1.4); setTimeout(() => { setState({ signedIn: true }); go('/clips'); }, 850); };
  const pretty = phone.replace(/\D/g, '').slice(0, 9).replace(/(\d{3})(\d{0,3})(\d{0,3})/, (_, a, b, c) => [a, b, c].filter(Boolean).join(' '));
  const agents = AGENTS.filter((a) => a.id !== 'glow');
  const line = agents[tick % agents.length];
  const f = FESTIVAL[festival];

  return (
    <div className={`login ${step === 'in' ? 'leaving' : ''}`}>
      <div className="login-title">
        <span className="kicker">HACKSTAGE 2026 · Fans &amp; Audience</span>
        <h1 className="title-xl" aria-label="GLOW">{'GLOW'.split('').map((c, i) => <span key={i} style={{ animationDelay: `${2.2 + i * 0.09}s` }}>{c}</span>)}</h1>
        <p className="lede">Un univers în care fiecare festival e o planetă, iar fiecare clip de-al tău devine <em>montat ca de festival</em>, cu emoția ta.</p>
      </div>

      <div className="pick-hint">
        <span className="kicker">Alege-ți planeta</span>
        <p>Atinge <b className="t-bp">Beach, Please!</b> sau <b className="t-nb">NIBIRU</b> pe hartă. Acum: <b>{f.family === 'NIBIRU' ? `NIBIRU · ${f.name}` : f.name}</b></p>
      </div>

      <Hud title="Acces fan" code={`RO · ${new Date(2027, 6, 10).getFullYear()}`} className="login-card">
        <div className="agent-tick" key={tick}><i style={{ background: line.color, color: line.color }} /><b>{line.name}</b><span>{line.ambient[tick % line.ambient.length]}</span></div>
        <form onSubmit={(e) => { e.preventDefault(); if (step === 'phone' && pretty.length >= 11) setStep('code'); else if (step === 'code' && code.length === 4) enter(); }}>
          {step === 'phone' ? (
            <>
              <label className="lbl" htmlFor="ph">Numărul tău de telefon</label>
              <div className="field"><span>RO +40</span><input id="ph" ref={input} inputMode="tel" autoComplete="tel" placeholder="7xx xxx xxx" value={pretty} onChange={(e) => setPhone(e.target.value)} /></div>
              <button className="btn" type="submit" disabled={pretty.length < 11}>Primește codul</button>
              <div className="or"><span>sau</span></div>
              <div className="duo">
                <button type="button" className="btn-o" onClick={() => { setPhone('712345678'); setStep('code'); }}>Apple</button>
                <button type="button" className="btn-o" onClick={() => { setPhone('712345678'); setStep('code'); }}>Google</button>
              </div>
            </>
          ) : (
            <>
              <label className="lbl">Cod trimis prin SMS la +40 {pretty || '712 345 678'}</label>
              <div className="otp">{[0, 1, 2, 3].map((i) => <span key={i} className={code[i] ? 'on' : ''}>{code[i] ?? ''}</span>)}</div>
              <button className="btn" type="submit" disabled={code.length < 4}>{step === 'in' ? 'Aterizezi…' : 'Intră în univers'}</button>
              <button type="button" className="lnk" onClick={() => { setStep('phone'); setCode(''); }}>Alt număr</button>
            </>
          )}
        </form>
      </Hud>

      <footer className="login-foot">
        <span>Fără recunoaștere facială</span><i /><span>Sunetul tău rămâne al tău — nimic fals</span><i /><span>9 festivaluri · 8 agenți</span>
      </footer>
    </div>
  );
}
