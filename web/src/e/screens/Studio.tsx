import { useEffect, useRef, useState } from 'react';
import { useCore, useUniverse } from '../App';
import { mediaUrl, useClipData } from '../../shared/media';
import { getState } from '../../shared/store';
import { CoreStudio } from '../core/CoreStudio';
import { Result } from './Result';

type Stage = 'dive' | 'core' | 'result';

/**
 * From the festival planet into GLOW's core and back:
 *  dive   — the universe camera flies into the GLOW star, its light becomes the living planet (concept A)
 *  core   — the editing moment from A: the clip dissolves into the planet, the agent-moons work, the edit comes back out
 *  result — the edit lands in the "after" phone; we are back in the universe, the festival planet behind (concept E)
 */
export function Studio({ clipId, startInResult, onResult, onCore }: { clipId: string; startInResult: boolean; onResult: (v: boolean) => void; onCore: (v: boolean) => void }) {
  const uni = useUniverse();
  const core = useCore();
  const data = useClipData(clipId);
  const [stage, setStage] = useState<Stage>(startInResult ? 'result' : 'dive');
  const [run, setRun] = useState(0);
  const timers = useRef<number[]>([]);
  const isChoir = clipId === 'choir';
  const local = getState().localFile;
  const beforeSrc = local ?? mediaUrl(isChoir ? 'fan_04' : clipId.startsWith('fan_') ? clipId : 'fan_01');
  const afterName = isChoir ? 'choir' : 'glow_fan_01';

  useEffect(() => { onResult(stage === 'result'); }, [stage, onResult]);

  // dive: fly into the star, the core fades in out of its light, then the universe stops rendering
  useEffect(() => {
    if (stage !== 'dive' || !uni || !core) return;
    uni.resume(); uni.setShot('core'); uni.setLabelMode('none'); uni.pulse(1.4);
    const t = (ms: number, f: () => void) => timers.current.push(window.setTimeout(f, ms));
    t(950, () => { core.resume(); core.setLayout('studio'); core.enter(); core.setLabelsVisible(true); onCore(true); });
    t(1900, () => { uni.pause(); setStage('core'); });
    return () => { timers.current.forEach(clearTimeout); timers.current = []; };
  }, [stage, uni, core, run, onCore]);

  // back out: the universe takes over again behind the result, the core fades away
  const toResult = () => {
    if (!uni || !core) return;
    uni.resume(); uni.setShot('result'); uni.setLabelMode('none');
    onCore(false);
    setStage('result');
    window.setTimeout(() => core.pause(), 900);
  };

  // leaving the studio from anywhere: never leave the core running or the universe paused
  useEffect(() => () => { onCore(false); uni?.resume(); window.setTimeout(() => core?.pause(), 900); }, [uni, core, onCore]);

  return (
    <>
      {stage === 'dive' && <div className="warp-flash" key={run} />}
      {stage === 'core' && <CoreStudio key={run} clipId={clipId} onDone={toResult} />}
      {stage === 'result' && data && (
        <Result clipId={clipId} beforeSrc={beforeSrc} afterName={afterName} data={data} isChoir={isChoir} onRerun={() => { setRun((r) => r + 1); setStage('dive'); }} />
      )}
    </>
  );
}
