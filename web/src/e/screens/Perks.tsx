import { useCallback, useEffect, useState } from 'react';
import { Hud } from '../App';
import { FESTIVAL, type FestivalId } from '../../shared/data';
import { errorCopy } from '../../shared/errors';
import {
  badgesOf, fetchMyPerks, forFestival, howToUnlock, needsTikTok, progressRatio, progressText, starsOf, stateOf,
  type LockedPerk, type MyPerks, type Star, type StarState, type UnlockedPerk,
} from '../../shared/perks';
import { go } from '../../shared/router';
import { getState, setState, useStore } from '../../shared/store';
import { shortTime } from '../../shared/stats';
import { highestLevelShown, levelOf, questsOf, rememberLevel, type LevelView } from '../../shared/glow';
import { useShareCard } from '../Celebration';

type Load = { kind: 'loading' } | { kind: 'error'; message: string } | { kind: 'ready'; perks: MyPerks };
type View = 'sky' | 'list';
const STATE_WORD: Record<StarState, string> = { lit: 'deblocat', demo: 'DEMO', used: 'folosit', dim: 'blocat' };
const RING = 2 * Math.PI * 15;

/** Perks as a constellation (US-07): every perk a star on the festival's sky, lit once unlocked. */
export function Perks({ perkId }: { perkId?: string }) {
  const festival = useStore((s) => s.festival);
  const userId = useStore((s) => s.user?.id ?? '');
  const [load, setLoad] = useState<Load>({ kind: 'loading' });
  const [view, setView] = useState<View>('sky');

  const loadPerks = useCallback(async () => {
    setLoad({ kind: 'loading' });
    try {
      const perks = await fetchMyPerks();
      setLoad({ kind: 'ready', perks });
      const user = getState().user;
      if (user) setState({ user: { ...user, badges: badgesOf(perks) } });
    } catch (error) {
      setLoad({ kind: 'error', message: errorCopy(error) });
    }
  }, []);
  useEffect(() => { void loadPerks(); }, [loadPerks]);

  const mine = load.kind === 'ready' ? forFestival(load.perks, festival) : null;
  const stars = mine ? starsOf(mine) : [];
  const unlocked = mine?.unlocked.find((p) => p.perk_id === perkId) ?? null;
  const locked = mine?.locked.find((p) => p.perk_id === perkId) ?? null;
  const open = (id: string) => go(`/perks/${id}`);
  const level = load.kind === 'ready' ? levelOf(load.perks, highestLevelShown(userId)) : null;
  const levelIndex = level?.index ?? null;
  useEffect(() => { if (levelIndex !== null) rememberLevel(userId, levelIndex); }, [userId, levelIndex]);

  return (
    <div className="perks">
      <div className="orbit-note">
        <span className="kicker">Perks · {FESTIVAL[festival].name}</span>
        <h1 className="title-l">Cerul tău de festival</h1>
        <p>Fiecare stea e un perk. Postezi clipuri GLOW, stelele se aprind.</p>
        {level && <LevelLine level={level} />}
      </div>
      {mine && stars.length > 0 && <Quests perks={load.kind === 'ready' ? load.perks : mine} festival={festival} />}
      <Hud title="Constelația ta" code={mine ? `${mine.unlocked.length} / ${stars.length}` : '…'} className="perks-panel">
        <div className="filters" role="group" aria-label="Afișare">
          {([['sky', 'Constelație'], ['list', 'Listă']] as [View, string][]).map(([k, l]) => (
            <button key={k} className={view === k ? 'on' : ''} aria-pressed={view === k} onClick={() => setView(k)}>{l}</button>
          ))}
        </div>
        {load.kind === 'loading' && <p className="clips-state" role="status">Se încarcă perks-urile…</p>}
        {load.kind === 'error' && (
          <div className="clips-state" role="alert">
            <p>Nu am putut încărca perks-urile. {load.message}</p>
            <button className="btn-o" onClick={() => void loadPerks()}>Încearcă din nou</button>
          </div>
        )}
        {mine && !stars.length && <p className="crew-empty">Perks în curând.</p>}
        {mine && stars.length > 0 && !mine.unlocked.length && (
          <p className="crew-empty">Încă nu ai stele aprinse. Postează un clip GLOW pe TikTok și leagă postarea. <button className="lnk" onClick={() => go('/clips')}>Clipurile mele</button></p>
        )}
        {stars.length > 0 && (view === 'sky' ? <Sky stars={stars} selected={perkId} onOpen={open} /> : <PerkList perks={mine!} selected={perkId} onOpen={open} />)}
      </Hud>
      {unlocked && <UnlockedDetail key={unlocked.perk_id} perk={unlocked} level={level?.level.name ?? ''} />}
      {locked && <LockedDetail key={locked.perk_id} perk={locked} />}
    </div>
  );
}

function Sky({ stars, selected, onOpen }: { stars: Star[]; selected?: string; onOpen: (id: string) => void }) {
  return (
    <div className="sky">
      <svg className="sky-lines" viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden="true">
        {stars.slice(1).map((star, i) => <line key={star.perkId} x1={stars[i].x} y1={stars[i].y} x2={star.x} y2={star.y} className={star.state === 'dim' ? 'dim' : ''} />)}
      </svg>
      {stars.map((star) => (
        <button key={star.perkId} className={`star ${star.state} ${star.perkId === selected ? 'on' : ''}`} style={{ left: `${star.x}%`, top: `${star.y}%` }}
          aria-label={`${star.title}: ${STATE_WORD[star.state]}`} aria-current={star.perkId === selected} onClick={() => onOpen(star.perkId)}>
          {star.state === 'dim' && (
            <svg viewBox="0 0 36 36" aria-hidden="true"><circle cx="18" cy="18" r="15" className="track" /><circle cx="18" cy="18" r="15" className="ring" strokeDasharray={`${star.ratio * RING} ${RING}`} /></svg>
          )}
          <i />
          <span>{star.title}</span>
        </button>
      ))}
    </div>
  );
}

function PerkList({ perks, selected, onOpen }: { perks: MyPerks; selected?: string; onOpen: (id: string) => void }) {
  const rows = [
    ...perks.unlocked.map((p) => ({ id: p.perk_id, title: p.title, status: STATE_WORD[stateOf(p)] })),
    ...perks.locked.map((p) => ({ id: p.perk_id, title: p.title, status: p.progress ? `blocat · ${progressText(p.progress)}` : 'blocat' })),
  ];
  return (
    <ul className="crew-list perk-list">
      {rows.map((row) => (
        <li key={row.id}>
          <button className={row.id === selected ? 'on' : ''} aria-current={row.id === selected} onClick={() => onOpen(row.id)}><b>{row.title}</b><span>{row.status}</span></button>
        </li>
      ))}
    </ul>
  );
}

const EFFECT_LINE: Record<NonNullable<UnlockedPerk['effect']>, string> = {
  badge: 'Activ: insigna apare lângă numele tău și pe clipurile tale.',
  priority_lane: 'Activ: clipurile tale intră primele la editare tot restul nopții.',
  staff_pick_credit: 'Activ: clipul ales poartă eticheta „Ales de festival”.',
};

function UnlockedDetail({ perk, level }: { perk: UnlockedPerk; level: string }) {
  const [copied, setCopied] = useState<'idle' | 'copied' | 'manual'>('idle');
  const { share, state: sharing } = useShareCard(level);
  const copy = () => { if (perk.code) navigator.clipboard.writeText(perk.code).then(() => setCopied('copied'), () => setCopied('manual')); };
  return (
    <Hud title={perk.title} code={STATE_WORD[stateOf(perk)].toUpperCase()} className="perk-detail">
      <p>{perk.description}</p>
      {perk.effect && <p className="perk-active">{EFFECT_LINE[perk.effect]}</p>}
      {perk.code && (
        <div className="crew-invite">
          <span>Codul tău</span>
          <b className={perk.used_at || perk.demo ? 'spent' : ''}>{perk.code}</b>
          {perk.used_at && <p className="perk-tag">folosit · {shortTime(perk.used_at)}</p>}
          {!perk.used_at && perk.demo && <p className="perk-tag demo">DEMO · nu poate fi folosit la festival până când festivalul aprobă perk-ul</p>}
          {!perk.used_at && !perk.demo && <button className="btn-o" onClick={copy}>Copiază codul</button>}
          {copied === 'copied' && <p role="status">Codul a fost copiat.</p>}
          {copied === 'manual' && <p role="status">Copiază codul de mai sus.</p>}
        </div>
      )}
      <button className="btn-o" disabled={sharing === 'working'} onClick={() => void share(perk)}>{sharing === 'working' ? 'Se pregătește poza…' : 'Distribuie'}</button>
      {sharing !== 'idle' && sharing !== 'working' && <p className="post-note" role="status">{sharing}</p>}
      {perk.from_clip_id && <button className="lnk" onClick={() => go(`/result/${perk.from_clip_id}`)}>Clipul care l-a deblocat</button>}
    </Hud>
  );
}

function LockedDetail({ perk }: { perk: LockedPerk }) {
  return (
    <Hud title={perk.title} code="BLOCAT" className="perk-detail">
      <p>{perk.description}</p>
      <p className="perk-how">{howToUnlock(perk.rule)}</p>
      {perk.progress && (
        <div className="perk-progress">
          <progress max={1} value={progressRatio(perk.progress)} aria-label="Cât mai ai" />
          <span>{progressText(perk.progress)}</span>
        </div>
      )}
      {needsTikTok(perk.rule) && <p className="perk-tag demo">necesită TikTok conectat · până atunci se deblochează doar ca DEMO</p>}
    </Hud>
  );
}

function LevelLine({ level }: { level: LevelView }) {
  return (
    <p className="glow-level">
      Nivelul tău: <b>{level.level.name}</b>
      {level.next ? <span> · încă {level.toNext} {level.toNext === 1 ? 'perk' : 'perks'} până la {level.next.name}</span> : <span> · cel mai înalt nivel</span>}
    </p>
  );
}

function Quests({ perks, festival }: { perks: MyPerks; festival: FestivalId }) {
  const { quests, surprise } = questsOf(perks, festival, { tiktokConnected: false });
  if (!quests.length && !surprise) return null;
  return (
    <Hud title="Misiunile serii" code={`${quests.length}`} className="quests-panel">
      <ol className="quests">
        {quests.map((quest) => <li key={quest.key}><b>{quest.text}</b><span>Deblochează: {quest.unlocks.join(', ')}</span></li>)}
      </ol>
      {surprise && <p className="post-note">Și o surpriză: echipa festivalului alege clipurile pe care le repostează.</p>}
    </Hud>
  );
}
