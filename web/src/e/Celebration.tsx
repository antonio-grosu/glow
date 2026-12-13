import { useCallback, useEffect, useRef, useState } from 'react';
import { Card } from '../design/Card';
import { SimulatedBadge } from '../design/SimulatedBadge';
import { Mascot } from './mascot/Mascot';
import { CRAB_PNG } from './mascot/stage';
import { errorCopy } from '../shared/errors';
import { highestLevelShown, levelOf, markCelebrated, notCelebrated, seenPerks } from '../shared/glow';
import { fetchMyPerks, type UnlockedPerk } from '../shared/perks';
import { renderShareCard, shareFileName, shareOrDownload, type ShareCard } from '../shared/shareCard';

/** "Distribuie" for one perk: the share card through the share sheet, or downloaded. */
export function useShareCard(level: string) {
  const [state, setState] = useState<'idle' | 'working' | string>('idle');
  const share = useCallback(async (perk: UnlockedPerk) => {
    const card: ShareCard = { perkId: perk.perk_id, title: perk.title, level, festival: perk.festival, demo: perk.demo };
    setState('working');
    try {
      const outcome = await shareOrDownload(await renderShareCard(card, CRAB_PNG), shareFileName(card), perk.title);
      setState(outcome === 'downloaded' ? 'Poza a fost descărcată.' : 'idle');
    } catch (error) {
      setState(`Poza nu a putut fi distribuită. ${errorCopy(error)}`);
    }
  }, [level]);
  return { share, state };
}

/** The perks this fan unlocked since the last visit, celebrated once: on opening a fan screen (userId set), never on staff or studio screens (null). */
export function CelebrationHost({ userId }: { userId: string | null }) {
  const [fresh, setFresh] = useState<{ perks: UnlockedPerk[]; level: string } | null>(null);
  useEffect(() => {
    if (!userId) return;
    let alive = true;
    fetchMyPerks().then(
      (perks) => {
        const perksToCelebrate = notCelebrated(perks, seenPerks(userId));
        if (alive && perksToCelebrate.length) setFresh({ perks: perksToCelebrate, level: levelOf(perks, highestLevelShown(userId)).level.name });
      },
      () => undefined,
    );
    return () => { alive = false; };
  }, [userId]);
  if (!fresh || !userId) return null;
  const done = () => { markCelebrated(userId, fresh.perks.map((p) => p.perk_id)); setFresh(null); };
  return <Celebration perks={fresh.perks} level={fresh.level} onDone={done} />;
}

export function Celebration({ perks, level, onDone }: { perks: UnlockedPerk[]; level: string; onDone: () => void }) {
  const close = useRef<HTMLButtonElement>(null);
  const { share, state } = useShareCard(level);
  useEffect(() => {
    close.current?.focus();
    const onKey = (e: KeyboardEvent) => { if (e.key === 'Escape') onDone(); };
    addEventListener('keydown', onKey);
    return () => removeEventListener('keydown', onKey);
  }, [onDone]);
  return (
    <div className="celebration" role="dialog" aria-modal="true" aria-labelledby="celebration-title">
      <Card heading={`Nivel: ${level}`} className="celebration-panel">
        <h2 id="celebration-title" className="title-m">{perks.length === 1 ? 'Ai deblocat un beneficiu!' : `Ai deblocat ${perks.length} beneficii!`}</h2>
        <ul className="celebration-list">
          {perks.map((perk) => (
            <li key={perk.perk_id}>
              <i className={`celebration-star ${perk.demo ? 'demo' : ''}`} aria-hidden="true" />
              <b>{perk.title}</b>{perk.demo && <SimulatedBadge />}
              <button className="btn-o" disabled={state === 'working'} onClick={() => void share(perk)}>Distribuie</button>
            </li>
          ))}
        </ul>
        {state !== 'idle' && state !== 'working' && <p className="post-note" role="status">{state}</p>}
        <button ref={close} className="btn" onClick={onDone}>Mai departe</button>
      </Card>
      <Mascot mood="celebrate" zIndex={61} />
    </div>
  );
}
