import { useEffect, useState } from 'react';
import { highestLevelShown, levelOf } from '../../shared/glow';
import { fetchMyPerks } from '../../shared/perks';

/**
 * The fan's glow level (FE-19, 0 Scânteie .. 3 Supernova) for the crab's light, or `undefined` while it is not known
 * (demo mode, offline, nothing stored yet): then the crab keeps its designed look, as everywhere else.
 *
 * At first the highest level this device has shown this fan; then the level counted from their perks, asked again
 * each time Glow comes to a place (`when`; null while Glow is not shown, and then nothing is asked). Between asks the
 * last level stays, so the light never dips; levelOf never goes below what this device has shown. Read only: Perks
 * and the Celebration remember the level they show.
 */
export function useGlowLevel(userId: string | null, when: string | null): number | undefined {
  const [level, setLevel] = useState<number | undefined>(undefined);
  useEffect(() => {
    // rememberLevel stores only levels above 0, so 0 here means nothing is known yet on this device
    setLevel(userId ? highestLevelShown(userId) || undefined : undefined);
  }, [userId]);
  useEffect(() => {
    if (!userId || when === null) return;
    let alive = true;
    fetchMyPerks().then(
      (perks) => { if (alive) setLevel(levelOf(perks, highestLevelShown(userId)).index); },
      () => {},                                        // no perks (demo, offline): keep what is known
    );
    return () => { alive = false; };
  }, [userId, when]);
  return level;
}
