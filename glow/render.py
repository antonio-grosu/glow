"""Renderer: EDL JSON -> vertical mp4 via ffmpeg. Reads only the EDL.

    python -m glow.render demo/fan_01.edl.json [--out runs/<id>/final.mp4]

How (one ffmpeg call for the picture and sound, after a quick loudness measurement):
  picture  every segment is its own input (-ss/-t, so long camera files are not decoded from the start),
           retimed for speed, fitted to 9:16 (fill = crop, letterbox = whole frame on black), then concatenated
  sound    the soundtrack's recording (audio.source: the fan's own; in an official highlight, the official camera's),
           cut at the same concert moment as each picture segment. Where the sound runs on
           across a cut (the next segment starts exactly where the previous one ended, as in POW's edits), it is
           taken in one piece, and a change of gain is a 20 ms ramp centred on the cut; where it jumps in time, 10 ms
           fades (no clicks). Then one fixed gain to the target loudness (measured in a first pass) and a peak
           limiter, so boosted moments (a +4 dB scream) never clip
  graphics transparent PNGs (glow/overlays.py) laid on top during their time window
"""
from __future__ import annotations

import json
import re
import sys
import tempfile
import time
from datetime import datetime
from pathlib import Path

from glow import edl as E
from glow.media import command_hint, probe, run, show_path
from glow.overlays import write_overlays

AUDIO_SR = 48000
FADE_S = 0.010             # fades where the sound jumps to another moment (no clicks)
RAMP_S = 0.020             # a gain change where the sound runs on across a cut (no dip, no click)
CONTIGUOUS_SAMPLES = 2     # the next segment's sound starts within this of where the previous ended = it runs on
# Ceiling of the limiter, applied on a 4x oversampled signal so it also catches inter-sample (true) peaks.
# Measured on the demo (see the backend notes in CLAUDE.md): at -15 LUFS this keeps the master at -1.9 dBTP, the decoded
# AAC at -0.8 dBTP (no clipping) and squashes the drops by only ~0.4 dB; at -14 LUFS the drops lost 1.2-2.2 dB.
LIMIT_DB = -2.0
# AAC can overshoot the master on very sharp hits (measured: up to +3.3 dB on a 2-minute clip that needed +2.4 dB of
# gain). So the soundtrack is test-encoded to AAC first; if the decoded true peak goes over MAX_AAC_PEAK_DB, the
# limiter's ceiling is lowered by the excess (never below LIMIT_FLOOR_DB) and the loudness measured again.
MAX_AAC_PEAK_DB = -1.0     # glow.verify allows -0.5 dBTP
LIMIT_FLOOR_DB = -5.0
# 5 ms / 50 ms: smooth enough that AAC does not turn the limited peaks into new overs (a 1 ms attack measured +1.1 dBTP
# after AAC); latency=1 compensates the look-ahead, so the sound does not shift (checked by glow.verify)
LIMITER = "attack=5:release=50:level=0:latency=1"
OVERSAMPLE = 4
VIDEO_ARGS = ["-c:v", "libx264", "-preset", "medium", "-crf", "20", "-maxrate", "8M", "-bufsize", "16M", "-pix_fmt", "yuv420p"]
AUDIO_ARGS = ["-c:a", "aac", "-b:a", "192k", "-ar", str(AUDIO_SR)]


class InvalidEDL(ValueError):
    """The EDL did not pass validation; .problems lists why."""

    def __init__(self, problems: list[str]):
        super().__init__("invalid EDL:\n  - " + "\n  - ".join(problems))
        self.problems = problems


def _fit(layout: str, w: int, h: int) -> str:
    if layout == "fill":
        return f"scale={w}:{h}:force_original_aspect_ratio=increase:flags=lanczos,crop={w}:{h}"
    return f"scale={w}:{h}:force_original_aspect_ratio=decrease:flags=lanczos,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black"


def audio_inputs(edl: E.EDL, root: Path) -> list[Path]:
    """The sound files the soundtrack is made of: audio.source's recording (the fan's, or in an official highlight the
    camera's), plus SENT's near sound if the EDL uses it (fan edits only)."""
    files = [E.resolve(edl.sources[edl.audio.source].path, root)]
    if edl.audio.near_stem:
        files.append(E.resolve(edl.audio.near_stem, root))
    return files


def near_factor(near_gain_db: float) -> float:
    """fan + k * near raises (k > 0) or lowers (k < 0) only the sound near the phone by near_gain_db."""
    return 10 ** (near_gain_db / 20) - 1


def sound_runs(edl: E.EDL) -> list[dict]:
    """Consecutive segments whose sound runs on without a jump: [{'start', 'segments': [(index, samples)]}]."""
    fps = edl.output.fps
    runs: list[dict] = []
    end = None
    for i, s in enumerate(edl.segments):
        start = round(E.fan_audio_start(edl, s) * AUDIO_SR)
        length = E.segment_frames(s, fps) * AUDIO_SR // fps
        if runs and abs(start - end) <= CONTIGUOUS_SAMPLES:
            runs[-1]["segments"].append((i, length))
            end += length
        else:
            runs.append({"start": start, "segments": [(i, length)]})
            end = start + length
    return runs


def _automation(values: list[float], lengths: list[int]) -> str:
    """Expression of t for a value that is constant per segment, with a RAMP_S ramp centred on every change."""
    expr, pos = f"{values[0]:.6f}", 0
    for j in range(1, len(values)):
        pos += lengths[j - 1]
        step = values[j] - values[j - 1]
        if abs(step) > 1e-9:
            t0 = pos / AUDIO_SR - RAMP_S / 2
            expr += f"{step:+.6f}*clip((t-{t0:.6f})/{RAMP_S},0,1)"
    return expr


def _audio_chain(edl: E.EDL, first_input: int) -> tuple[str, list[dict]]:
    """Filtergraph for the soundtrack (ends in [acat]) + per-segment audio plan.
    Inputs: the fan recording at first_input, SENT's near sound at first_input + 1 (if the EDL has one).
    Per run of segments whose sound runs on: out = gain(t) * (fan + k(t) * near), k = near_factor(near_gain_db)."""
    near = edl.audio.near_stem is not None
    mono = "aformat=channel_layouts=mono"    # a plain wav does not say it is mono; amerge needs to know
    runs = sound_runs(edl)
    r = len(runs)
    parts = [f"[{first_input}:a]aresample={AUDIO_SR},{mono},asplit={r}" + "".join(f"[as{i}]" for i in range(r))]
    if near:
        parts.append(f"[{first_input + 1}:a]aresample={AUDIO_SR},{mono},asplit={r}" + "".join(f"[ns{i}]" for i in range(r)))
    plan = []
    for i, run_ in enumerate(runs):
        idx = [j for j, _ in run_["segments"]]
        lengths = [n for _, n in run_["segments"]]
        start, total = run_["start"], sum(lengths)
        segs = [edl.segments[j] for j in idx]
        trim = f"atrim=start_sample={start}:end_sample={start + total},asetpts=PTS-STARTPTS"
        gain = _automation([10 ** (s.audio.gain_db / 20) for s in segs], lengths)
        dur = total / AUDIO_SR
        fades = f"afade=t=in:d={FADE_S},afade=t=out:st={dur - FADE_S:.6f}:d={FADE_S}"
        if near:
            # same moment from both files, then: fan + k * near (the concert part of the recording is untouched)
            k = _automation([near_factor(s.audio.near_gain_db) for s in segs], lengths)
            parts.append(f"[as{i}]{trim}[af{i}]")
            parts.append(f"[ns{i}]{trim}[nf{i}]")
            parts.append(f"[af{i}][nf{i}]amerge=inputs=2,aeval='(val(0)+({k})*val(1))*({gain})':c=mono,{mono},{fades}[ac{i}]")
        else:
            parts.append(f"[as{i}]{trim},aeval='val(0)*({gain})':c=mono,{mono},{fades}[ac{i}]")
        pos = start
        for j, n in run_["segments"]:
            s = edl.segments[j]
            plan.append({"fan_audio_start_s": pos / AUDIO_SR, "samples": n, "gain_db": s.audio.gain_db,
                         "near_gain_db": s.audio.near_gain_db, "sound_run": i + 1})
            pos += n
    parts.append("".join(f"[ac{i}]" for i in range(r)) + f"concat=n={r}:v=0:a=1[acat]")
    return ";".join(parts), plan


def _master(gain_db: float, limit_db: float = LIMIT_DB) -> str:
    """Final gain + peak limiter applied to the whole soundtrack."""
    lim = f"alimiter=limit={10 ** (limit_db / 20):.4f}:{LIMITER}"
    return f"volume={gain_db}dB,aresample={AUDIO_SR * OVERSAMPLE},{lim},aresample={AUDIO_SR}"


def _measure(edl: E.EDL, root: Path, master: str | None) -> dict:
    """Integrated loudness (LUFS) and true peak (dBTP) of the soundtrack, with the ITU BS.1770 meter (ebur128): the
    same meter glow.verify uses on the final clip. (loudnorm's own measurement read up to 1.1 dB louder on 10 s clips.)"""
    graph, _ = _audio_chain(edl, 0)
    graph += f";[acat]{master + ',' if master else ''}ebur128=peak=true[aout]"
    inputs = [arg for f in audio_inputs(edl, root) for arg in ("-i", str(f))]
    log = run(["ffmpeg", "-hide_banner", "-nostats", *inputs, "-filter_complex", graph, "-map", "[aout]", "-f", "null", "-"])
    summary = log[log.rfind("Summary:"):]
    i = re.search(r"I:\s+(-?[\d.]+) LUFS", summary)
    tp = re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary)
    if not i or not tp:
        raise RuntimeError("ebur128 did not print its measurement")
    return {"input_i": float(i.group(1)), "input_tp": float(tp.group(1))}


def _aac_peak(edl: E.EDL, root: Path, master: str) -> float:
    """True peak (dBTP) of the soundtrack after AAC encoding and decoding, as a viewer's phone will play it."""
    graph, _ = _audio_chain(edl, 0)
    graph += f";[acat]{master}[aout]"
    inputs = [arg for f in audio_inputs(edl, root) for arg in ("-i", str(f))]
    with tempfile.TemporaryDirectory() as tmp:
        probe_file = Path(tmp) / "probe.m4a"
        run(["ffmpeg", "-y", "-hide_banner", "-nostats", *inputs, "-filter_complex", graph, "-map", "[aout]", *AUDIO_ARGS,
             str(probe_file)])
        log = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(probe_file), "-af", "ebur128=peak=true", "-f", "null", "-"])
    summary = log[log.rfind("Summary:"):]
    return float(re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary).group(1))


def measure_loudness(edl: E.EDL, root: Path) -> dict:
    """Find the gain that brings the soundtrack to the target loudness *after* the limiter (audio only, fast):
    measure the raw soundtrack, then through gain + limiter and correct; then check the peak after AAC and lower the
    limiter's ceiling if AAC would overshoot (see MAX_AAC_PEAK_DB)."""
    target = edl.audio.loudness_lufs
    raw = _measure(edl, root, None)
    gain, limit, peak = target - float(raw["input_i"]), LIMIT_DB, None
    for _ in range(4):
        limited = _measure(edl, root, _master(round(gain, 2), limit))
        gain += target - float(limited["input_i"])
        peak = _aac_peak(edl, root, _master(round(gain, 2), limit))
        if peak <= MAX_AAC_PEAK_DB or limit <= LIMIT_FLOOR_DB:
            break
        limit = max(LIMIT_FLOOR_DB, limit - (peak - MAX_AAC_PEAK_DB) - 0.2)
    return {"raw_i": float(raw["input_i"]), "raw_tp": float(raw["input_tp"]), "gain_db": round(gain, 2),
            "limit_db": round(limit, 2), "aac_peak_db": peak}


def build_command(edl: E.EDL, out_path: Path, overlay_pngs: list[Path], loud: dict, root: Path) -> tuple[list[str], list[dict]]:
    w, h, fps = edl.output.width, edl.output.height, edl.output.fps
    cmd = ["ffmpeg", "-y", "-hide_banner", "-nostats"]
    graph, segs = [], []
    starts = E.segment_starts(edl)
    for i, s in enumerate(edl.segments):
        src = edl.sources[s.source]
        path = E.resolve(src.path, root)
        frames = E.segment_frames(s, fps)
        src_fps = probe(str(path))["video"]["fps"]
        # seek half a source frame early so the first frame is the one nearest to in_s (no off-by-one from float time)
        ss = max(0.0, s.in_s - 0.5 / src_fps)
        read = frames / fps * s.speed + 1.0
        cmd += ["-ss", f"{ss:.6f}", "-t", f"{read:.6f}", "-i", str(path)]
        graph.append(f"[{i}:v]setpts=(PTS-STARTPTS)/{s.speed},fps={fps},{_fit(s.layout, w, h)},setsar=1,trim=end_frame={frames},setpts=PTS-STARTPTS[v{i}]")
        segs.append({"index": i + 1, "source": s.source, "in_s": s.in_s, "out_s": s.out_s, "speed": s.speed, "layout": s.layout,
                     "start_frame": starts[i], "frames": frames})
    n = len(edl.segments)
    graph.append("".join(f"[v{i}]" for i in range(n)) + f"concat=n={n}:v=1:a=0[vcat]")

    sound = audio_inputs(edl, root)
    for f in sound:
        cmd += ["-i", str(f)]
    agraph, aplan = _audio_chain(edl, n)
    for seg, a in zip(segs, aplan, strict=True):
        seg.update(a)
    graph.append(agraph)

    # one fixed gain to the target loudness, then a peak limiter (no sync shift: its look-ahead is compensated)
    graph.append(f"[acat]{_master(loud['gain_db'], loud['limit_db'])}[aout]")

    last = "vcat"
    for j, (o, png) in enumerate(zip(edl.overlays, overlay_pngs, strict=True)):
        k = n + len(sound) + j
        cmd += ["-i", str(png)]
        graph.append(f"[{last}][{k}:v]overlay=0:0:enable='between(t,{o.start_s},{o.end_s})'[ov{j}]")
        last = f"ov{j}"
    graph.append(f"[{last}]format=yuv420p[vout]")

    cmd += ["-filter_complex", ";".join(graph), "-map", "[vout]", "-map", "[aout]",
            "-r", str(fps), *VIDEO_ARGS,
            *AUDIO_ARGS, "-movflags", "+faststart", str(out_path)]
    return cmd, segs


def render(data: dict | E.EDL, out_path: str | Path, root: Path = E.ROOT) -> dict:
    """Render the EDL to out_path. Writes overlays and render.json next to it. Returns the render report."""
    problems = E.validate(data, root=root)
    if problems:
        raise InvalidEDL(problems)
    edl = E.parse(data)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    t0 = time.perf_counter()
    pngs = write_overlays(edl.overlays, edl.output.width, edl.output.height, out_path.parent)
    loud = measure_loudness(edl, root)
    cmd, segs = build_command(edl, out_path, pngs, loud, root)
    run(cmd)
    seconds = round(time.perf_counter() - t0, 2)

    report = {
        "out": str(out_path),
        "purpose": edl.purpose,
        "seconds": seconds,
        "metrics": E.compute_metrics(edl),
        "output": edl.output.model_dump(),
        "segments": segs,
        "loudness": loud,
        "overlays": [str(p) for p in pngs],
        "ffmpeg": cmd,
    }
    (out_path.parent / "render.json").write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n")
    return report


def main() -> None:
    args = sys.argv[1:]
    if not args or args[0].startswith("-"):
        sys.exit("usage: python -m glow.render <edl.json> [--out runs/<id>/final.mp4]")
    edl_path = Path(args[0])
    if not edl_path.is_file():
        sys.exit(f"EDL not found: {edl_path}")
    if "--out" in args:
        out = Path(args[args.index("--out") + 1])
    else:
        out = E.ROOT / "runs" / f"render_{edl_path.stem.replace('.edl', '')}_{datetime.now():%Y%m%d-%H%M%S}" / "final.mp4"
    try:
        report = render(E.load(edl_path), out)
    except InvalidEDL as e:
        sys.exit(str(e))
    m, loud, edl = report["metrics"], report["loudness"], E.parse(E.load(edl_path))
    pov = f"sound of {edl.audio.source}" if edl.purpose == E.OFFICIAL_HIGHLIGHT else f"fan POV {m['fan_pov_ratio']:.0%}"
    print(f"rendered {show_path(out)} in {report['seconds']} s: {m['duration_s']} s, {m['cuts']} cuts, "
          f"{pov}, gain {loud['gain_db']:+} dB to {edl.audio.loudness_lufs} LUFS")
    print(f"check it: {command_hint(f'python -m glow.verify {edl_path} {show_path(out)}')}")


if __name__ == "__main__":
    main()
