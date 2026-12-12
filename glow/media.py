"""Small helpers around ffmpeg/ffprobe, shared by the validator, the renderer and the checks."""
from __future__ import annotations

import json
import subprocess
from functools import cache
from pathlib import Path

import numpy as np


class FFmpegError(RuntimeError):
    """ffmpeg or ffprobe failed; the message carries the end of its log."""


def run(cmd: list[str]) -> str:
    """Run ffmpeg/ffprobe and return stderr (ffmpeg logs there). Raise FFmpegError with the log tail on failure."""
    p = subprocess.run(cmd, capture_output=True, text=True)
    if p.returncode != 0:
        tail = "\n".join(p.stderr.strip().splitlines()[-15:])
        raise FFmpegError(f"{cmd[0]} failed (exit {p.returncode}):\n{tail}")
    return p.stderr


@cache
def probe(path: str) -> dict:
    """ffprobe a media file: {'duration', 'video': {...} | None, 'audio': {...} | None}."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_format", "-show_streams", "-of", "json", str(path)],
        capture_output=True, text=True,
    )
    if out.returncode != 0:
        raise FFmpegError(f"ffprobe cannot read {path}: {out.stderr.strip()}")
    info = json.loads(out.stdout)
    video = next((s for s in info["streams"] if s["codec_type"] == "video"), None)
    audio = next((s for s in info["streams"] if s["codec_type"] == "audio"), None)
    res = {"duration": float(info["format"]["duration"]), "video": None, "audio": None}
    if video:
        num, den = video["r_frame_rate"].split("/")
        res["video"] = {"width": int(video["width"]), "height": int(video["height"]), "fps": float(num) / float(den),
                        "duration": float(video.get("duration", res["duration"]))}
    if audio:
        res["audio"] = {"sample_rate": int(audio["sample_rate"]), "channels": int(audio["channels"]),
                        "duration": float(audio.get("duration", res["duration"]))}
    return res


def decode_audio(path: str | Path, sr: int = 48000, start: float = 0.0, dur: float | None = None) -> np.ndarray:
    """Decode audio to mono float32 at `sr` Hz, optionally only [start, start+dur]."""
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.6f}", "-i", str(path)]
    if dur is not None:
        cmd += ["-t", f"{dur:.6f}"]
    cmd += ["-vn", "-ac", "1", "-ar", str(sr), "-f", "f32le", "-"]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        raise FFmpegError(p.stderr.decode(errors="replace")[-800:])
    return np.frombuffer(p.stdout, dtype=np.float32).copy()


def decode_frames(path: str | Path, vf: str, w: int, h: int, start: float = 0.0, dur: float | None = None) -> np.ndarray:
    """Decode video frames through the filter `vf` (which must output w x h) as grayscale uint8, shape (n, h, w)."""
    cmd = ["ffmpeg", "-v", "error", "-ss", f"{start:.6f}", "-i", str(path)]
    if dur is not None:
        cmd += ["-t", f"{dur:.6f}"]
    # passthrough: return the decoded frames as they are (the default may duplicate a frame to fill a timestamp gap)
    cmd += ["-an", "-vf", f"{vf},format=gray", "-fps_mode", "passthrough", "-f", "rawvideo", "-"]
    p = subprocess.run(cmd, capture_output=True)
    if p.returncode != 0:
        raise FFmpegError(p.stderr.decode(errors="replace")[-800:])
    return np.frombuffer(p.stdout, dtype=np.uint8).reshape(-1, h, w).copy()


def pick_frames(path: str | Path, vf: str, w: int, h: int, wanted: set[int]) -> dict[int, np.ndarray]:
    """Decode a video from its very first frame (no seeking) and keep only the frame numbers in `wanted`.
    Independent of how the renderer seeks, so it is a fair ground truth. Grayscale uint8 (h, w)."""
    if not wanted:
        return {}
    last = max(wanted)
    cmd = ["ffmpeg", "-v", "error", "-i", str(path), "-an", "-vf", f"{vf},format=gray", "-fps_mode", "passthrough",
           "-frames:v", str(last + 1), "-f", "rawvideo", "-"]
    size, out = w * h, {}
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) as p:
        for n in range(last + 1):
            buf = p.stdout.read(size)
            if len(buf) < size:
                break
            if n in wanted:
                out[n] = np.frombuffer(buf, dtype=np.uint8).reshape(h, w).copy()
    return out


def show_path(path: str | Path) -> str:
    """A path as the user sees it on their laptop: relative to the repo (inside Docker the repo is /app)."""
    root = Path(__file__).resolve().parent.parent
    p = Path(path).resolve()
    return str(p.relative_to(root)) if p.is_relative_to(root) else str(path)


def command_hint(cmd: str) -> str:
    """How to type a command: with the docker prefix when we are running inside the container."""
    return f"docker compose run --rm glow {cmd}" if Path("/.dockerenv").exists() else cmd
