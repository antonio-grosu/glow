"""Check a rendered clip against its EDL: python -m glow.verify <edl.json> <final.mp4>

Not "does it look fine" but "is every frame and every sample where the EDL says":
  file      resolution, fps, exact frame count, sound as long as the picture
  picture   3 frames per segment are compared (SSIM) with the source frames around where they should come from,
            decoded from the very start of the source (no seeking, so it does not share the renderer's mechanics);
            the best match must be exactly the expected source frame (catches a cut that is off by one frame)
  sound     every segment's sound is cross-correlated with what the EDL asks for (audio.source's recording: the fan's,
            with SENT's near sound raised or lowered; in an official highlight, the official camera's own): offset
            must be <= 1 ms, and its level must follow the EDL gain
  near      with a near stem: per segment, out = a*(fan - near) + b*near is fitted; b/a must equal near_gain_db (+-1 dB)
  clicks    no sample jump at a cut bigger than the music around it
  loudness  integrated loudness within 1 LU of the target
  clipping  true peak of the decoded clip <= -0.5 dBTP (the master itself is limited to ~-2 dBTP before AAC)
Writes verify.json and contact_sheet.jpg next to the clip. Exit code 1 if anything fails.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont
from scipy.ndimage import binary_dilation, maximum_filter1d, uniform_filter
from scipy.signal import correlate

from glow import edl as E
from glow import fonts
from glow.media import decode_audio, decode_frames, pick_frames, probe, run, show_path
from glow.overlays import logo_png, text_png
from glow.render import AUDIO_SR, LIMIT_DB, _fit, near_factor, sound_runs

TW, TH = 180, 320            # size at which frames are compared (small enough to ignore grain and codec noise)
SEARCH = 5                   # source frames searched on each side of the expected one
MIN_SSIM = 0.85
TIE = 0.002                  # SSIM difference treated as a tie (static shots)
MAX_AUDIO_LAG_MS = 1.0
GAIN_TOLERANCE_DB = 1.0     # level of a segment vs what the EDL asks, read where the limiter is idle (_quiet_level)
LOUDNESS_TOLERANCE = 1.0
NEAR_TOLERANCE_DB = 1.0
NEAR_MEASURABLE = 0.1        # the near sound must be at least -20 dB vs the rest of the segment to measure its gain
MAX_DECODED_TP_DB = -0.5    # after AAC: no clipping on any player, with a margin


def source_frame_shown(k: int, source_frames_per_output_frame: float) -> int:
    """Which source frame (counted from the segment's first) output frame k shows. ffmpeg's fps filter puts source
    frame j at output frame round(j / r) and shows the last one placed at or before k: j < r * (k + 0.5)."""
    return int(np.ceil(source_frames_per_output_frame * (k + 0.5) - 1e-6)) - 1


def _ssim(a: np.ndarray, b: np.ndarray, mask: np.ndarray) -> float:
    a, b = a.astype(np.float64), b.astype(np.float64)
    c1, c2 = (0.01 * 255) ** 2, (0.03 * 255) ** 2
    ma, mb = uniform_filter(a, 7), uniform_filter(b, 7)
    saa = uniform_filter(a * a, 7) - ma * ma
    sbb = uniform_filter(b * b, 7) - mb * mb
    sab = uniform_filter(a * b, 7) - ma * mb
    m = ((2 * ma * mb + c1) * (2 * sab + c2)) / ((ma * ma + mb * mb + c1) * (saa + sbb + c2))
    return float(m[~mask].mean())


def _overlay_masks(edl: E.EDL) -> list[tuple[float, float, np.ndarray]]:
    """(start, end, mask) for every overlay: the pixels covered by text or logo, which we must not compare.
    Drawn again from the EDL, so the check does not need the renderer's files."""
    out = []
    w, h = edl.output.width, edl.output.height
    for o in edl.overlays:
        im = text_png(o, w, h) if isinstance(o, E.TextOverlay) else logo_png(o, w, h)
        alpha = np.asarray(im.getchannel("A").resize((TW, TH), Image.BILINEAR)) > 6
        out.append((o.start_s, o.end_s, binary_dilation(alpha, iterations=3)))
    return out


def _check(name: str, ok: bool, detail: str) -> dict:
    return {"name": name, "ok": bool(ok), "detail": detail}


def _loudness(path: Path) -> tuple[float, float]:
    log = run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af", "ebur128=peak=true", "-f", "null", "-"])
    summary = log[log.rfind("Summary:"):]
    i = float(re.search(r"I:\s+(-?[\d.]+) LUFS", summary).group(1))
    tp = float(re.search(r"Peak:\s+(-?[\d.]+|-inf) dBFS", summary).group(1))
    return i, tp


def _quiet_level(seg: np.ndarray, expected: np.ndarray, ceiling_db: float):
    """Level (dB) of the rendered sound vs what the EDL asks, read only where the limiter cannot have acted: where the
    rendered sound itself stays 2 dB under the limiter's ceiling for 60 ms on each side (its attack and release; a
    limited sound sits at the ceiling). Decided on the output, so a wrong gain in the EDL cannot hide a segment.
    Returns (level, seconds read) or None if less than 50 ms qualifies."""
    reach = int(0.06 * AUDIO_SR)
    idle = (maximum_filter1d(np.abs(seg), size=2 * reach + 1) < 10 ** ((ceiling_db - 2.0) / 20)) & \
        (maximum_filter1d(np.abs(expected), size=2 * reach + 1) > 1e-3)                     # not silence either
    if idle.sum() < 0.05 * AUDIO_SR:
        return None
    level = 20 * np.log10((np.sqrt(np.mean(seg[idle] ** 2)) + 1e-12) / (np.sqrt(np.mean(expected[idle] ** 2)) + 1e-12))
    return float(level), float(idle.sum() / AUDIO_SR)


def _limiter_ceiling(video: Path) -> float:
    """The limiter ceiling the renderer used for this clip (it can lower it to keep AAC from clipping): read from
    render.json next to the clip if it is this clip's report, else the usual ceiling."""
    try:
        report = json.loads((video.parent / "render.json").read_text())
        if Path(report["out"]).name == video.name:
            return float(report["loudness"]["limit_db"])
    except (OSError, KeyError, ValueError, TypeError):
        pass
    return LIMIT_DB


def _contact_sheet(edl: E.EDL, out_frames_rgb: list[tuple[str, Image.Image]], path: Path) -> None:
    cols, tw, th, pad = 6, 216, 384, 8
    rows = (len(out_frames_rgb) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * (tw + pad) + pad, rows * (th + 34 + pad) + pad), (16, 16, 20))
    d = ImageDraw.Draw(sheet)
    font = ImageFont.truetype(str(fonts.semibold()), 15)
    for k, (label, im) in enumerate(out_frames_rgb):
        x, y = pad + (k % cols) * (tw + pad), pad + (k // cols) * (th + 34 + pad)
        sheet.paste(im.resize((tw, th)), (x, y))
        d.text((x + 2, y + th + 6), label, font=font, fill=(230, 230, 230))
    sheet.save(path, quality=88)


def verify(data: dict | E.EDL, video: str | Path, root: Path = E.ROOT) -> dict:
    edl = E.parse(data)
    video = Path(video)
    fps, w, h = edl.output.fps, edl.output.width, edl.output.height
    starts = E.segment_starts(edl)
    frames = [E.segment_frames(s, fps) for s in edl.segments]
    total = sum(frames)
    checks: list[dict] = []

    # ---------------------------------------------------------------- file
    info = probe(str(video))
    v, a = info["video"], info["audio"]
    checks.append(_check("resolution", v and (v["width"], v["height"]) == (w, h), f"{v and v['width']}x{v and v['height']} (expected {w}x{h})"))
    checks.append(_check("fps", v and abs(v["fps"] - fps) < 1e-3, f"{v and v['fps']} (expected {fps})"))
    out = decode_frames(video, f"scale={TW}:{TH}", TW, TH)
    checks.append(_check("frame count", len(out) == total, f"{len(out)} frames (expected {total} = {total / fps:.3f} s)"))
    checks.append(_check("sound track", a is not None, "present" if a else "missing"))
    if a:
        diff = abs(a["duration"] - len(out) / fps)
        checks.append(_check("sound length", diff <= 0.04, f"{a['duration']:.3f} s vs picture {len(out) / fps:.3f} s (diff {diff * 1000:.0f} ms)"))

    # ---------------------------------------------------------------- picture
    # which source frames each sampled output frame should show (+- SEARCH around it, to find the best match)
    masks = _overlay_masks(edl)
    samples = []  # (segment index, output frame, expected source frame)
    wanted: dict[tuple[str, str], set[int]] = {}
    for i, s in enumerate(edl.segments):
        src_fps = probe(str(E.resolve(edl.sources[s.source].path, root)))["video"]["fps"]
        for k in sorted({2, frames[i] // 2, frames[i] - 3}):
            n = starts[i] + k
            if not 0 <= k < frames[i] or n >= len(out):
                continue
            expected = round(s.in_s * src_fps) + source_frame_shown(k, src_fps * s.speed / fps)
            samples.append((i, n, expected))
            wanted.setdefault((s.source, s.layout), set()).update(range(max(0, expected - SEARCH), expected + SEARCH + 1))
    truth = {key: pick_frames(E.resolve(edl.sources[key[0]].path, root), f"{_fit(key[1], w, h)},scale={TW}:{TH}", TW, TH, idx)
             for key, idx in wanted.items()}

    picture_rows = []
    for i, n, expected in samples:
        s = edl.segments[i]
        t = n / fps
        mask = np.zeros((TH, TW), bool)
        for a0, a1, m in masks:
            if a0 <= t < a1:
                mask |= m
        frames_src = truth[(s.source, s.layout)]
        scores = {j: _ssim(out[n], frames_src[j], mask) for j in range(expected - SEARCH, expected + SEARCH + 1) if j in frames_src}
        best = max(scores, key=scores.get) if scores else None
        here = scores.get(expected)
        ok = here is not None and here >= MIN_SSIM and here >= scores[best] - TIE
        others = [v for j, v in scores.items() if j != expected]
        picture_rows.append({"segment": i + 1, "out_frame": n, "expected_src_frame": expected,
                             "best_offset": (best - expected) if best is not None else None,
                             "ssim": round(here, 4) if here is not None else None,
                             "margin": round(here - max(others), 4) if here is not None and others else None, "ok": bool(ok)})

    sheet: list[tuple[str, Image.Image]] = []
    for i, s in enumerate(edl.segments):
        mid = starts[i] + frames[i] // 2
        rgb = subprocess.run(["ffmpeg", "-v", "error", "-ss", f"{mid / fps:.4f}", "-i", str(video), "-frames:v", "1",
                              "-vf", "scale=216:384", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"], capture_output=True).stdout
        if len(rgb) == 216 * 384 * 3:
            sheet.append((f"#{i + 1} {s.source.split(':')[1].removesuffix('.mp4')} {s.in_s}-{s.out_s}", Image.frombytes("RGB", (216, 384), rgb)))
    bad = [r for r in picture_rows if not r["ok"]]
    worst = min((r["ssim"] or 0) for r in picture_rows) if picture_rows else 0
    margins = [r["margin"] for r in picture_rows if r["margin"] is not None]
    checks.append(_check("picture in place", not bad and picture_rows,
                         f"{len(picture_rows) - len(bad)}/{len(picture_rows)} sampled frames match their exact source frame "
                         f"(lowest SSIM {worst:.3f}; closest neighbour frame scores {min(margins) if margins else 0:.3f} lower)"
                         + (f"; wrong: {bad}" if bad else "")))

    # ---------------------------------------------------------------- sound
    audio_rows = []
    if a:
        song = decode_audio(video, AUDIO_SR)
        fan_path = E.resolve(edl.sources[edl.audio.source].path, root)
        fan = decode_audio(fan_path, AUDIO_SR)
        near = decode_audio(E.resolve(edl.audio.near_stem, root), AUDIO_SR) if edl.audio.near_stem else None
        if near is not None:
            near = np.pad(near, (0, max(0, len(fan) - len(near))))[: len(fan)]
        guard, search = int(0.05 * AUDIO_SR), int(0.2 * AUDIO_SR)
        near_rows, pairs = [], []
        for i, s in enumerate(edl.segments):
            o0 = starts[i] * AUDIO_SR // fps + guard
            o1 = (starts[i] + frames[i]) * AUDIO_SR // fps - guard
            if o1 - o0 < int(0.1 * AUDIO_SR) or o1 > len(song):
                continue
            seg = song[o0:o1]
            f0 = round(E.fan_audio_start(edl, s) * AUDIO_SR) + guard
            lo = max(0, f0 - search)
            # what the EDL asks for under this segment: the fan's recording, with the near sound raised or lowered
            expected = fan if near is None else fan + near_factor(s.audio.near_gain_db) * near
            ref = expected[lo:f0 + (o1 - o0) + search]
            c = correlate(ref, seg, mode="valid", method="fft")
            lag = int(np.argmax(c)) - (f0 - lo)
            matched = expected[f0 + lag:f0 + lag + len(seg)]
            level = 20 * np.log10((np.sqrt(np.mean(seg ** 2)) + 1e-9) / (np.sqrt(np.mean(matched ** 2)) + 1e-9))
            audio_rows.append({"segment": i + 1, "lag_ms": round(lag / AUDIO_SR * 1000, 3), "level_db": round(float(level), 2),
                               "gain_db": s.audio.gain_db})
            pairs.append((seg, matched))
            if near is not None:
                # least squares: out = alpha * (fan - near) + beta * near  ->  near gain actually applied = beta / alpha
                nr = near[f0 + lag:f0 + lag + len(seg)]
                rest = fan[f0 + lag:f0 + lag + len(seg)] - nr
                if np.sqrt(np.mean(nr ** 2)) >= NEAR_MEASURABLE * np.sqrt(np.mean(rest ** 2)):
                    (alpha, beta), *_ = np.linalg.lstsq(np.stack([rest, nr], axis=1), seg, rcond=None)
                    got = 20 * np.log10(max(beta, 1e-9) / max(alpha, 1e-9))
                    near_rows.append({"segment": i + 1, "near_gain_db": s.audio.near_gain_db, "measured_db": round(float(got), 2)})
        lags = [abs(r["lag_ms"]) for r in audio_rows]
        if edl.purpose == E.OFFICIAL_HIGHLIGHT:
            whose = (f"against {edl.audio.source}'s own recording, incl. "
                     f"{sum(s.source != edl.audio.source for s in edl.segments)} segments where the picture is another camera")
        else:
            whose = f"incl. {sum(edl.sources[s.source].kind == 'official' for s in edl.segments)} segments where the picture is an official camera"
        checks.append(_check("sound in place", audio_rows and max(lags) <= MAX_AUDIO_LAG_MS,
                             f"{len(audio_rows)} segments, largest offset {max(lags) if lags else '?'} ms (max {MAX_AUDIO_LAG_MS} ms), "
                             + whose))
        # level per segment: must follow the EDL gains. Only the limiter may change levels on top of them, and only
        # where the sound is loud, so the level is read where it cannot have acted (see _quiet_level). The master gain
        # (the same for the whole clip) is the median over segments.
        ceiling = _limiter_ceiling(video)
        quiet = [_quiet_level(seg, m, ceiling) for seg, m in pairs]
        got = [q[0] - r["gain_db"] for r, q in zip(audio_rows, quiet, strict=True) if q]
        master = float(np.median(got)) if got else 0.0
        measured = []
        for r, q in zip(audio_rows, quiet if audio_rows else [], strict=True):
            r["quiet_s"] = round(q[1], 2) if q else 0.0
            r["level_vs_plan_db"] = round(q[0] - r["gain_db"] - master, 2) if q else None
            if q:
                measured.append(r)
        bad = [r for r in measured if abs(r["level_vs_plan_db"]) > GAIN_TOLERANCE_DB]
        worst = max(measured, key=lambda r: abs(r["level_vs_plan_db"])) if measured else None
        checks.append(_check("segment gains", bool(measured) and not bad,
                             f"{len(measured) - len(bad)}/{len(measured)} measurable segments at the level the EDL asks "
                             f"(+-{GAIN_TOLERANCE_DB} dB, read where the limiter is idle; {len(audio_rows) - len(measured)} too loud "
                             f"throughout to read); largest difference {worst['level_vs_plan_db'] if worst else '?'} dB"))
        if near is not None:
            errs = [abs(r["measured_db"] - r["near_gain_db"]) for r in near_rows]
            checks.append(_check("near gains", near_rows and max(errs) <= NEAR_TOLERANCE_DB,
                                 f"sound near the phone raised/lowered as planned in {sum(e <= NEAR_TOLERANCE_DB for e in errs)}/{len(near_rows)} "
                                 f"measurable segments (largest error {max(errs) if errs else '?':.2f} dB, max {NEAR_TOLERANCE_DB} dB)"))
        # clicks: where the sound jumps to another moment, the biggest sample jump at the cut must not exceed what the
        # music itself does nearby. Where the sound runs on across a cut it is one piece of the recording (the
        # renderer takes it in one go), so the only thing to check there is that it is in place (above).
        jumps = [r["segments"][0][0] for r in sound_runs(edl)][1:]
        diff = np.abs(np.diff(song))
        worst_click = 0.0
        for i in jumps:
            b = starts[i] * AUDIO_SR // fps
            near = diff[max(0, b - 48):b + 48]
            around = np.concatenate([diff[max(0, b - 9600):max(0, b - 480)], diff[b + 480:b + 9600]])
            if len(near) and len(around):
                worst_click = max(worst_click, float(near.max() / (around.max() + 1e-9)))
        runs_on = len(edl.segments) - 1 - len(jumps)
        checks.append(_check("no clicks at cuts", worst_click <= 1.0,
                             f"largest jump at the {len(jumps)} cut(s) where the sound jumps in time is {worst_click:.2f}x the "
                             f"largest jump in the music around it; at {runs_on} cut(s) the sound runs on in one piece"))
        i_lufs, tp = _loudness(video)
        checks.append(_check("loudness", abs(i_lufs - edl.audio.loudness_lufs) <= LOUDNESS_TOLERANCE,
                             f"{i_lufs} LUFS (target {edl.audio.loudness_lufs} +-{LOUDNESS_TOLERANCE})"))
        checks.append(_check("no clipping", tp <= MAX_DECODED_TP_DB,
                             f"true peak of the decoded clip {tp} dBTP (max {MAX_DECODED_TP_DB})"))

    sheet_path = video.parent / "contact_sheet.jpg"
    if sheet:
        _contact_sheet(edl, sheet, sheet_path)
    report = {"ok": all(c["ok"] for c in checks), "purpose": edl.purpose, "video": str(video), "checks": checks,
              "picture": picture_rows, "sound": audio_rows, "near": near_rows if a else [], "contact_sheet": str(sheet_path)}
    (video.parent / "verify.json").write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    if len(sys.argv) != 3:
        sys.exit("usage: python -m glow.verify <edl.json> <final.mp4>")
    edl_path, video = Path(sys.argv[1]), Path(sys.argv[2])
    for p, what in ((edl_path, "EDL"), (video, "video")):
        if not p.is_file():
            sys.exit(f"{what} not found: {p}")
    report = verify(E.load(edl_path), video)
    for c in report["checks"]:
        print(f"{'PASS' if c['ok'] else 'FAIL'}  {c['name']:<18} {c['detail']}")
    print(f"\n{'ALL CHECKS PASSED' if report['ok'] else 'SOME CHECKS FAILED'}  "
          f"(details: {show_path(video.parent / 'verify.json')}, frames: {show_path(report['contact_sheet'])})")
    sys.exit(0 if report["ok"] else 1)


if __name__ == "__main__":
    main()
