"""Renderer: EDL JSON -> vertical mp4 via ffmpeg. Reads only the EDL.

    python -m glow.render demo/fan_01.edl.json [--out runs/<id>/final.mp4]

How (one ffmpeg call for the picture and sound, after a quick loudness measurement):
  picture  every segment is its own input (-ss/-t, so long camera files are not decoded from the start),
           retimed for speed, fitted to 9:16 (fill = crop, letterbox = whole frame on black), then concatenated
  sound    the fan's own recording, cut at the same concert moment as each picture segment, with the segment's
           gain and 10 ms fades at every cut (no clicks); then one fixed gain to the target loudness (measured in a
           first pass) and a peak limiter, so boosted moments (a +4 dB scream) never clip
  graphics transparent PNGs (glow/overlays.py) laid on top during their time window
"""
from __future__ import annotations

import json
import re
import sys
import time
from datetime import datetime
from pathlib import Path

from glow import edl as E
from glow.media import command_hint, probe, run, show_path
from glow.overlays import write_overlays

AUDIO_SR = 48000
FADE_S = 0.010
TRUE_PEAK_DB = -1.0      # streaming spec for the master before encoding
# Ceiling of the limiter, applied on a 4x oversampled signal so it also catches inter-sample (true) peaks.
# Measured on the demo (see the backend notes in CLAUDE.md): at -15 LUFS this keeps the master at -1.9 dBTP, the decoded
# AAC at -0.8 dBTP (no clipping) and squashes the drops by only ~0.4 dB; at -14 LUFS the drops lost 1.2-2.2 dB.
LIMIT_DB = -2.0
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
    """The sound files the soundtrack is made of: the fan's recording, plus SENT's near sound if the EDL uses it."""
    files = [E.resolve(edl.sources[edl.audio.source].path, root)]
    if edl.audio.near_stem:
        files.append(E.resolve(edl.audio.near_stem, root))
    return files


def near_factor(near_gain_db: float) -> float:
    """fan + k * near raises (k > 0) or lowers (k < 0) only the sound near the phone by near_gain_db."""
    return 10 ** (near_gain_db / 20) - 1


def _audio_chain(edl: E.EDL, first_input: int) -> tuple[str, list[dict]]:
    """Filtergraph for the soundtrack (ends in [acat]) + per-segment audio plan.
    Inputs: the fan recording at first_input, SENT's near sound at first_input + 1 (if the EDL has one)."""
    fps = edl.output.fps
    n = len(edl.segments)
    near = edl.audio.near_stem is not None
    mono = "aformat=channel_layouts=mono"    # a plain wav does not say it is mono; amerge needs to know
    parts = [f"[{first_input}:a]aresample={AUDIO_SR},{mono},asplit={n}" + "".join(f"[as{i}]" for i in range(n))]
    if near:
        parts.append(f"[{first_input + 1}:a]aresample={AUDIO_SR},{mono},asplit={n}" + "".join(f"[ns{i}]" for i in range(n)))
    plan = []
    for i, s in enumerate(edl.segments):
        frames = E.segment_frames(s, fps)
        start = round(E.fan_audio_start(edl, s) * AUDIO_SR)
        length = frames * AUDIO_SR // fps
        dur = length / AUDIO_SR
        trim = f"atrim=start_sample={start}:end_sample={start + length},asetpts=PTS-STARTPTS"
        finish = f"volume={s.audio.gain_db}dB,afade=t=in:d={FADE_S},afade=t=out:st={dur - FADE_S:.6f}:d={FADE_S}[ac{i}]"
        if near:
            # same moment from both files, then: fan + k * near (the concert part of the recording is untouched)
            parts.append(f"[as{i}]{trim}[af{i}]")
            parts.append(f"[ns{i}]{trim}[nf{i}]")
            parts.append(f"[af{i}][nf{i}]amerge=inputs=2,pan=mono|c0=c0{near_factor(s.audio.near_gain_db):+.6f}*c1,{finish}")
        else:
            parts.append(f"[as{i}]{trim},{finish}")
        plan.append({"fan_audio_start_s": start / AUDIO_SR, "samples": length, "gain_db": s.audio.gain_db,
                     "near_gain_db": s.audio.near_gain_db})
    parts.append("".join(f"[ac{i}]" for i in range(n)) + f"concat=n={n}:v=0:a=1[acat]")
    return ";".join(parts), plan


def _last_json(log: str) -> dict:
    blocks = re.findall(r"\{[^{}]*\}", log, flags=re.S)
    if not blocks:
        raise RuntimeError("loudnorm did not print its measurement")
    return json.loads(blocks[-1])


def _master(gain_db: float) -> str:
    """Final gain + peak limiter applied to the whole soundtrack."""
    lim = f"alimiter=limit={10 ** (LIMIT_DB / 20):.4f}:{LIMITER}"
    return f"volume={gain_db}dB,aresample={AUDIO_SR * OVERSAMPLE},{lim},aresample={AUDIO_SR}"


def _measure(edl: E.EDL, root: Path, master: str | None) -> dict:
    graph, _ = _audio_chain(edl, 0)
    graph += f";[acat]{master + ',' if master else ''}loudnorm=I={edl.audio.loudness_lufs}:TP={TRUE_PEAK_DB}:LRA=11:print_format=json[aout]"
    inputs = [arg for f in audio_inputs(edl, root) for arg in ("-i", str(f))]
    log = run(["ffmpeg", "-hide_banner", "-nostats", *inputs, "-filter_complex", graph, "-map", "[aout]", "-f", "null", "-"])
    return _last_json(log)


def measure_loudness(edl: E.EDL, root: Path) -> dict:
    """Find the gain that brings the soundtrack to the target loudness *after* the limiter (audio only, fast):
    measure the raw soundtrack, then measure again through gain + limiter and correct once."""
    target = edl.audio.loudness_lufs
    raw = _measure(edl, root, None)
    gain = target - float(raw["input_i"])
    limited = _measure(edl, root, _master(round(gain, 2)))
    gain += target - float(limited["input_i"])
    return {"raw_i": float(raw["input_i"]), "raw_tp": float(raw["input_tp"]), "gain_db": round(gain, 2), "limit_db": LIMIT_DB}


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
    graph.append(f"[acat]{_master(loud['gain_db'])}[aout]")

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
    m, loud = report["metrics"], report["loudness"]
    print(f"rendered {show_path(out)} in {report['seconds']} s: {m['duration_s']} s, {m['cuts']} cuts, "
          f"fan POV {m['fan_pov_ratio']:.0%}, gain {loud['gain_db']:+} dB to {E.parse(E.load(edl_path)).audio.loudness_lufs} LUFS")
    print(f"check it: {command_hint(f'python -m glow.verify {edl_path} {show_path(out)}')}")


if __name__ == "__main__":
    main()
