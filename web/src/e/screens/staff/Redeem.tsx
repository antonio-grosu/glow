import { useState, type FormEvent } from 'react';
import { Card } from '../../../design/Card';
import { Button } from '../../../design/Button';
import { Input } from '../../../design/Input';
import { Badge } from '../../../design/Badge';
import { EmptyState } from '../../../design/EmptyState';
import { SimulatedBadge } from '../../../design/SimulatedBadge';
import './staff.css';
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
    <div className="staff-screen staff-design">
      <Card heading="Validează perk" className="staff-panel redeem-panel">
        <form className="redeem-form" onSubmit={check}>
          <Input label="Codul fanului" id="perk-code" value={typed} placeholder="K7Q2-9MZD" autoCapitalize="characters" autoComplete="off" spellCheck={false} inputMode="text"
            onChange={(e) => { setTyped(e.target.value); setStep({ kind: 'idle' }); setConfirming(false); }} />
          <Button className="redeem-btn" type="submit" disabled={!typed.trim() || step.kind === 'working'}>{step.kind === 'working' ? 'Se verifică…' : 'Verifică'}</Button>
        </form>
        <div className="redeem-result" aria-live="polite">
          {answer?.kind === 'invalid' && <EmptyState title="Cod invalid" />}
          {answer?.kind === 'too_many' && <div role="alert"><EmptyState title={TOO_MANY} /></div>}
          {step.kind === 'error' && <div role="alert"><EmptyState title="Nu am putut verifica codul.">{step.message}</EmptyState></div>}
          {found && (
            <Card className={`redeem-card ${found.status}`}>
              <div><Badge tone={found.status === 'valid' ? 'success' : found.status === 'used' ? 'error' : 'warning'}>{BADGE[found.status]}</Badge>{found.status === 'demo' && <> <SimulatedBadge /></>}</div>
              <b>{found.perk.title}</b>
              <span>{FESTIVAL[found.perk.festival]?.name ?? found.perk.festival} · <span className="ds-num">{showPerkCode(found.code)}</span></span>
              <p>{statusLine(found)}</p>
              {found.status === 'valid' && !confirming && <Button className="redeem-btn" onClick={() => setConfirming(true)}>Folosește</Button>}
              {found.status === 'valid' && confirming && (
                <div className="redeem-confirm">
                  <p>Dai perk-ul acum? Codul nu mai poate fi folosit după asta.</p>
                  <Button className="redeem-btn" onClick={() => void run(() => redeemCode(found.code, found))}>Da, folosește</Button>
                  <Button variant="secondary" className="redeem-btn" onClick={() => setConfirming(false)}>Renunță</Button>
                </div>
              )}
            </Card>
          )}
        </div>
      </Card>
    </div>
  );
}
