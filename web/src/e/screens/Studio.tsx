import { useEffect, useMemo, useRef, useState } from 'react';
import { Hud, useCore, useUniverse } from '../App';
import { useGlowRun, type RunStart } from '../../shared/backend';
import { isPlaceholderClip, runOf, useServerClip } from '../../shared/clips';
import { errorCopy } from '../../shared/errors';
import { mediaUrl } from '../../shared/media';
import { crewRunPath } from '../../shared/crewClips';
import { buildRun, type ClipKind } from '../../shared/pipeline';
import { go, hashQuery } from '../../shared/router';
import { getState } from '../../shared/store';
import { CoreStudio } from '../core/CoreStudio';
import { Result } from './Result';

type Stage = 'dive' | 'core' | 'result';
type StudioProps = { clipId: string; startInResult: boolean; onResult: (v: boolean) => void; onCore: (v: boolean) => void };

/** The fan's own upload and the placeholder clips run here; any other id is a clip on the server, followed as it is. */
export function Studio(props: StudioProps) {
  const ownUpload = getState().upload?.clipId === props.clipId;
  return ownUpload || isPlaceholderClip(props.clipId) ? <LocalStudio {...props} /> : <FollowedStudio {...props} />;
}

function LocalStudio(props: StudioProps) {
  const { clipId, startInResult } = props;
  const isChoir = clipId === 'choir';
  const upload = getState().upload;
  const ownFile = upload?.clipId === clipId ? upload.file : null;
  const fileUrl = useMemo(() => ownFile && URL.createObjectURL(ownFile), [ownFile]);
  useEffect(() => () => { if (fileUrl) URL.revokeObjectURL(fileUrl); }, [fileUrl]);
  const beforeSrc = fileUrl ?? mediaUrl(isChoir ? 'fan_04' : clipId.startsWith('fan_') ? clipId : 'fan_01');
  return <StudioRun {...props} beforeSrc={beforeSrc} clipName={ownFile?.name ?? `${clipId}.mp4`} follow={null} kind="solo" crewId={null} live={(run) => !isChoir && (!startInResult || run > 0)} />;
}

function FollowedStudio(props: StudioProps) {
  const found = useServerClip(props.clipId);
  const follow = useMemo(() => (found.state === 'found' ? runOf(found.clip) : null), [found]);
  if (found.state === 'loading') return null;
  if (found.state === 'found' && follow) {
    const crewId = found.clip.kind === 'crew' ? hashQuery(location.hash).get('crew') : null;
    return <StudioRun {...props} beforeSrc={found.clip.before_url ?? ''} clipName={found.clip.original_name} follow={follow} kind={found.clip.kind} crewId={crewId} live={() => true} />;
  }
  return (
    <Hud title="Clip" code={found.state === 'error' ? 'EROARE' : '404'} className="clip-missing">
      <h2 className="title-m">{found.state === 'error' ? errorCopy(found.error) : 'Clipul nu există'}</h2>
      <button className="btn" onClick={() => go('/clips')}>Înapoi la clipurile mele</button>
    </Hud>
  );
}

/**
 * From the festival planet into GLOW's core and back:
 *  dive   — the universe camera flies into the GLOW star, its light becomes the living planet (concept A)
 *  core   — the editing moment from A: the clip dissolves into the planet, the agent-moons work, the edit comes back out
 *  result — the edit lands in the "after" phone; we are back in the universe, the festival planet behind (concept E)
 */
function StudioRun({ clipId, startInResult, onResult, onCore, beforeSrc, clipName, follow, kind, crewId, live }: StudioProps & { beforeSrc: string; clipName: string; follow: RunStart | null; kind: ClipKind; crewId: string | null; live: (run: number) => boolean }) {
  const uni = useUniverse();
  const core = useCore();
  const [stage, setStage] = useState<Stage>(startInResult ? 'result' : 'dive');
  const [run, setRun] = useState(0);
  const timers = useRef<number[]>([]);
  const isChoir = clipId === 'choir';
  const glowRun = useGlowRun({ clipId, beforeSrc, clipName, attempt: run, live: live(run), follow, kind });
  const script = useMemo(() => buildRun(glowRun.input, kind), [glowRun.input, kind]);
  const rerun = () => { setRun((r) => r + 1); setStage('dive'); };

  useEffect(() => { onResult(stage === 'result'); }, [stage, onResult]);

  useEffect(() => {
    if (follow && glowRun.runId && glowRun.runId !== follow.id) go(crewRunPath('studio', glowRun.runId, crewId));
  }, [follow, glowRun.runId, crewId]);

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
      {stage === 'core' && <CoreStudio key={run} clipId={clipId} beforeSrc={beforeSrc} glowRun={glowRun} script={script} crewId={crewId} onDone={toResult} onRetry={rerun} />}
      {stage === 'result' && glowRun.afterSrc && (
        <Result clipId={clipId} beforeSrc={beforeSrc} afterSrc={glowRun.afterSrc} downloadSrc={glowRun.downloadSrc} postClipId={glowRun.mode === 'live' && glowRun.finished ? glowRun.runId : null} results={script.results} isChoir={isChoir} kind={kind} crewId={crewId} simulated={glowRun.mode === 'simulated'} onRerun={rerun} />
      )}
    </>
  );
}
