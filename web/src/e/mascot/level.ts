import { useEffect, useState } from 'react';
import { highestLevelShown, levelOf } from '../../shared/glow';
import { fetchMyPerks } from '../../shared/perks';

/**
 * The fan's glow level (FE-19, 0 Scânteie .. 3 Supernova) for the crab's light: at once the highest level this device
 * has shown, then the level counted from the fan's perks when they load (never lower, as levelOf keeps it). Read
 * only: Perks and the Celebration remember the level they show. Asked again each time Glow comes to a new place
 * (`when`), so a perk unlocked meanwhile shows; without a user (Glow not shown) it is 0 and nothing is asked.
 */
export function useGlowLevel(userId: string | null, when: string): number {
  const [level, setLevel] = useState(0);
  useEffect(() => {
    if (!userId) { setLevel(0); return; }
    setLevel(highestLevelShown(userId));
    let alive = true;
    fetchMyPerks().then(
      (perks) => { if (alive) setLevel(levelOf(perks, highestLevelShown(userId)).index); },
      () => {},                                        // no perks (demo, offline): the level this device has shown
    );
    return () => { alive = false; };
  }, [userId, when]);
  return level;
}
