import { useState, type FormEvent } from 'react';
import { Hud } from '../../App';
import { FESTIVAL } from '../../../shared/data';
import { errorCopy } from '../../../shared/errors';
import { checkCode, normalizePerkCode, redeemCode, showPerkCode, statusLine, type Checked, type CodeStatus } from '../../../shared/redeem';

type Step = { kind: 'idle' } | { kind: 'working' } | { kind: 'answer'; answer: Checked } | { kind: 'error'; message: string };
const BADGE: Record<CodeStatus, string> = { valid: 'Valid', used: 'Folosit', demo: 'DEMO' };
const TOO_MANY = 'Prea multe verificări · așteaptă un minut';

/** "Validează perk" (US-16): one big field, one big button, made for one hand at the gate. */
export function Redeem() {
  const [typed, setTyped] = useState('');
  const [step, setStep] = useState<Step>({ kind: 'idle' });
  const [confirming, setConfirming] = useState(false);

  const run = async (action: () => Promise<Checked>) => {
    setStep({ kind: 'working' });
    setConfirming(false);
    try {
      setStep({ kind: 'answer', answer: await action() });
    } catch (error) {
      setStep({ kind: 'error', message: errorCopy(error) });
    }
  };
  const check = (e: FormEvent) => {
    e.preventDefault();
    const code = normalizePerkCode(typed);
    if (!code) return setStep({ kind: 'answer', answer: { kind: 'invalid' } });
    void run(() => checkCode(code));
  };
  const answer = step.kind === 'answer' ? step.answer : null;
  const found = answer?.kind === 'found' ? answer.check : null;

  return (
    <div className="staff-screen">
      <Hud title="Validează perk" code="staff" className="staff-panel redeem-panel">
        <form className="redeem-form" onSubmit={check}>
          <label htmlFor="perk-code">Codul fanului</label>
          <input id="perk-code" value={typed} placeholder="K7Q2-9MZD" autoCapitalize="characters" autoComplete="off" spellCheck={false} inputMode="text"
            onChange={(e) => { setTyped(e.target.value); setStep({ kind: 'idle' }); setConfirming(false); }} />
          <button className="btn redeem-btn" type="submit" disabled={!typed.trim() || step.kind === 'working'}>{step.kind === 'working' ? 'Se verifică…' : 'Verifică'}</button>
        </form>
        <div className="redeem-result" aria-live="polite">
          {answer?.kind === 'invalid' && <p className="redeem-card invalid"><b>Cod invalid</b></p>}
          {answer?.kind === 'too_many' && <p className="redeem-card invalid" role="alert">{TOO_MANY}</p>}
          {step.kind === 'error' && <p className="redeem-card invalid" role="alert">Nu am putut verifica codul. {step.message}</p>}
          {found && (
            <div className={`redeem-card ${found.status}`}>
              <span className="redeem-badge">{BADGE[found.status]}</span>
              <b>{found.perk.title}</b>
              <span>{FESTIVAL[found.perk.festival]?.name ?? found.perk.festival} · {showPerkCode(found.code)}</span>
              <p>{statusLine(found)}</p>
              {found.status === 'valid' && !confirming && <button className="btn redeem-btn" onClick={() => setConfirming(true)}>Folosește</button>}
              {found.status === 'valid' && confirming && (
                <div className="redeem-confirm">
                  <p>Dai perk-ul acum? Codul nu mai poate fi folosit după asta.</p>
                  <button className="btn redeem-btn" onClick={() => void run(() => redeemCode(found.code, found))}>Da, folosește</button>
                  <button className="btn-o redeem-btn" onClick={() => setConfirming(false)}>Renunță</button>
                </div>
              )}
            </div>
          )}
        </div>
      </Hud>
    </div>
  );
}
