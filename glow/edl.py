"""Edit Decision List (EDL) v1: the contract between GLOW, the agents and the renderer. See CLAUDE.md section 6.

Two kinds of time:
  in_s / out_s      seconds inside the segment's own source file
  master_offset_s   where t=0 of a source file sits on the concert's master timeline
                    (from SYNC for fan clips, from footage/metadata.json for official cameras)
Two purposes (EDL.purpose), each with its own rules in validate():
  fan_edit            (default) a fan's clip: at least 60% fan footage, and the soundtrack is the fan's own recording:
                      for every segment the renderer takes the fan audio of the same concert moment, even when the
                      picture is an official camera
  official_highlight  DIRECTOR's highlights: only official cameras, and the soundtrack is one camera's own recording
                      (audio.source), taken at the same concert moment as every picture in the same way

    python -m glow.edl check demo/fan_01.edl.json   # list problems + metrics
    python -m glow.edl schema                       # JSON Schema (for the LLM tool call in milestone 6)
"""
from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from glow.media import FFmpegError, probe

ROOT = Path(__file__).resolve().parent.parent
MIN_FAN_POV = 0.6          # CLAUDE.md 4.2: the fan's footage is the spine of the clip
MIN_SEGMENT_S = 0.3
SPEED_RANGE = (0.25, 4.0)
GAIN_RANGE_DB = (-24.0, 6.0)    # boosting a phone recording that is already at max only hits the limiter
NEAR_GAIN_RANGE_DB = (-24.0, 9.0)
STEM_DURATION_TOLERANCE_S = 0.05
MAX_TEXT_CHARS = 90
FPS_ALLOWED = (24, 25, 30, 50, 60)
FAN_EDIT, OFFICIAL_HIGHLIGHT = "fan_edit", "official_highlight"
# Longest clip that is still a Short / Reel on every platform: YouTube Shorts stop at 3 minutes, and Instagram does not
# recommend Reels over 3 minutes to people who do not follow the account (TikTok allows 10). How long a clip really is
# depends on the fan's moments (POW decides); this is only the ceiling.
PLATFORM_MAX_S = 180.0


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Output(_Strict):
    width: int = 1080
    height: int = 1920
    fps: int = 30
    max_duration_s: float = PLATFORM_MAX_S


class Source(_Strict):
    path: str = Field(description="file path, relative to the repo root")
    kind: Literal["fan", "official"] = Field(description="fan phone clip, or an official festival camera (never CCTV)")
    master_offset_s: float = Field(description="where t=0 of this file sits on the concert's master timeline, in seconds")
    sync_status: Literal["ok", "unsure", "not_found"] | None = Field(
        None, description="SYNC's verdict on master_offset_s for fan clips; empty when the offset is known (metadata, set by hand)")


class AudioPlan(_Strict):
    source: str = Field(description="key of the source whose own recording is the soundtrack of the whole clip: the fan "
                                    "clip in a fan edit, the official camera in an official highlight")
    loudness_lufs: float = Field(-15.0, description="target loudness of the final clip (LUFS)")
    near_stem: str | None = Field(None, description="SENT's near.wav for that fan clip: the sound near the phone (the fan "
                                                    "and the people around), same timing as the clip; needed for near_gain_db")


class SegmentAudio(_Strict):
    gain_db: float = Field(0.0, description="volume change of audio.source's recording (the fan's; the official "
                                            "camera's in an official highlight) during this segment")
    near_gain_db: float = Field(0.0, description="volume change of only the sound near the phone (the fan's scream up, "
                                                 "nearby talking down); the concert in the recording is left as it is")


class Segment(_Strict):
    source: str = Field(description="key in `sources`")
    in_s: float = Field(description="start, seconds inside the source file")
    out_s: float = Field(description="end, seconds inside the source file")
    speed: float = Field(1.0, description="1 = real time, 0.5 = slow motion (picture only; the sound stays real time)")
    layout: Literal["fill", "letterbox"] = Field("fill", description="fill = crop to full screen; letterbox = whole frame centred on black")
    reason: str = Field(description="why this cut, shown in the edit report")
    audio: SegmentAudio = SegmentAudio()


class TextOverlay(_Strict):
    type: Literal["text"]
    text: str
    start_s: float
    end_s: float
    position: Literal["top", "lower"] = "top"


class LogoOverlay(_Strict):
    type: Literal["logo"]
    festival: Literal["beachplease", "nibiru"] = "beachplease"
    start_s: float
    end_s: float


Overlay = Annotated[Union[TextOverlay, LogoOverlay], Field(discriminator="type")]


class EDL(_Strict):
    version: Literal[1] = 1
    purpose: Literal["fan_edit", "official_highlight"] = Field(
        FAN_EDIT, description="fan_edit (default): a fan's clip, at least 60% fan footage, with the fan's own sound. "
                              "official_highlight: only the festival's official cameras, with the sound of the camera "
                              "in audio.source; no fan footage, no near sound")
    output: Output = Output()
    sources: dict[str, Source]
    audio: AudioPlan
    segments: list[Segment] = Field(min_length=1)
    overlays: list[Overlay] = []
    metrics: dict | None = Field(None, description="filled in by GLOW (compute_metrics); ignored when validating")


# ------------------------------------------------------------------ timing shared by validator, renderer and checks
def segment_frames(seg: Segment, fps: int) -> int:
    """Length of a segment in the final clip, in frames."""
    return round((seg.out_s - seg.in_s) / seg.speed * fps)


def segment_starts(edl: EDL) -> list[int]:
    """Frame at which every segment starts in the final clip."""
    starts, pos = [], 0
    for s in edl.segments:
        starts.append(pos)
        pos += segment_frames(s, edl.output.fps)
    return starts


def fan_audio_start(edl: EDL, seg: Segment) -> float:
    """Second inside the soundtrack's recording (audio.source: the fan's; in an official highlight, the camera's) that
    plays under this segment (same concert moment as the picture)."""
    src, fan = edl.sources[seg.source], edl.sources[edl.audio.source]
    return src.master_offset_s + seg.in_s - fan.master_offset_s


def picture_runs_on(prev: Segment, seg: Segment) -> bool:
    """The picture continues across this boundary (same file, the next frame): not a cut, e.g. the sound's gain
    changes there, or the same shot goes into slow motion."""
    return seg.source == prev.source and abs(seg.in_s - prev.out_s) < 1e-3


def compute_metrics(edl: EDL) -> dict:
    """Length, share of fan footage, and cuts (only where the picture changes)."""
    fps = edl.output.fps
    frames = [segment_frames(s, fps) for s in edl.segments]
    total = sum(frames)
    fan = sum(f for f, s in zip(frames, edl.segments, strict=True) if s.source in edl.sources and edl.sources[s.source].kind == "fan")
    return {
        "duration_s": round(total / fps, 3),
        "fan_pov_ratio": round(fan / total, 3) if total else 0.0,
        "fan_s": round(fan / fps, 3),
        "official_s": round((total - fan) / fps, 3),
        "cuts": sum(not picture_runs_on(a, b) for a, b in zip(edl.segments, edl.segments[1:], strict=False)),
    }


def apply_mix_plan(data: dict, sent: dict, min_overlap: float = 0.3) -> dict:
    """Copy SENT's mix plan into an EDL (a new dict): every segment gets the near_gain_db of the plan interval that
    covers most of the fan audio under it (if it covers at least min_overlap of the segment), else 0."""
    out = json.loads(json.dumps(data))
    edl = parse(out)
    out["audio"]["near_stem"] = sent["near_stem"]
    for raw, seg in zip(out["segments"], edl.segments, strict=True):
        a = fan_audio_start(edl, seg)
        b = a + segment_frames(seg, edl.output.fps) / edl.output.fps     # the sound under it runs in real time
        best, cover = 0.0, 0.0
        for m in sent["mix_plan"]:
            o = max(0.0, min(b, m["end"]) - max(a, m["start"])) / (b - a)
            if o > cover:
                best, cover = m["near_gain_db"], o
        raw.setdefault("audio", {})["near_gain_db"] = best if cover >= min_overlap else 0.0
    return out


# ------------------------------------------------------------------ loading + validation
def resolve(path: str, root: Path = ROOT) -> Path:
    p = Path(path)
    return p if p.is_absolute() else root / p


def parse(data: dict | EDL) -> EDL:
    return data if isinstance(data, EDL) else EDL.model_validate(data)


def load(path: str | Path) -> dict:
    return json.loads(Path(path).read_text())


def _pydantic_message(err: dict) -> str:
    loc = list(err["loc"])
    if len(loc) >= 2 and loc[0] in ("segments", "overlays") and isinstance(loc[1], int):
        head = f"{loc[0][:-1]} {loc[1] + 1}"
        loc = loc[2:]
        if loc and loc[0] in ("text", "logo"):  # discriminated union adds the type name
            loc = loc[1:]
    else:
        head = ""
    where = ".".join(str(x) for x in loc)
    return f"{head}{': ' if head and where else ''}{where}: {err['msg']}" if (head or where) else err["msg"]


def validate(data: dict | EDL, check_files: bool = True, root: Path = ROOT) -> list[str]:
    """Return every problem with the EDL in plain words (empty list = valid), by the rules of its purpose: a fan edit
    needs >= 60% fan footage and the fan's own sound; an official highlight only official cameras, the sound of one
    of them (audio.source) under every segment, and no near sound.
    With check_files, also opens the source files (existence, duration, audio track)."""
    try:
        edl = parse(data)
    except ValidationError as e:
        return [_pydantic_message(x) for x in e.errors()]

    problems: list[str] = []
    out = edl.output
    if out.width % 2 or out.height % 2:
        problems.append(f"output: width and height must be even numbers (got {out.width}x{out.height})")
    if out.height <= out.width:
        problems.append(f"output: must be vertical (height > width), e.g. 1080x1920; got {out.width}x{out.height}")
    if out.fps not in FPS_ALLOWED:
        problems.append(f"output: fps must be one of {FPS_ALLOWED}, got {out.fps}")
    if not 0 < out.max_duration_s <= PLATFORM_MAX_S:
        problems.append(f"output: max_duration_s must be between 0 and {PLATFORM_MAX_S:.0f} s (the longest Short / Reel), "
                        f"got {out.max_duration_s}")

    durations: dict[str, float] = {}
    has_audio: dict[str, bool] = {}
    if check_files:
        for key, src in edl.sources.items():
            path = resolve(src.path, root)
            if not path.exists():
                problems.append(f"source '{key}': file not found: {src.path}")
                continue
            try:
                info = probe(str(path))
            except FFmpegError as e:
                problems.append(f"source '{key}': cannot read {src.path} ({e})")
                continue
            if not info["video"]:
                problems.append(f"source '{key}': {src.path} has no video track")
            durations[key] = info["duration"]
            has_audio[key] = info["audio"] is not None

    # the soundtrack: the fan's own recording in a fan edit, one official camera's in an official highlight
    official = edl.purpose == OFFICIAL_HIGHLIGHT
    track = edl.sources.get(edl.audio.source)
    sound_ok = False
    if track is None:
        problems.append(f"audio.source '{edl.audio.source}' is not one of the sources")
    elif not official and track.kind != "fan":
        problems.append(f"audio.source '{edl.audio.source}' is an official camera: the soundtrack must be the fan's own recording (CLAUDE.md 6)")
    elif official and track.kind != "official":
        problems.append(f"audio.source '{edl.audio.source}' is a fan clip: the sound of an official highlight must be the "
                        "recording of one of the official cameras")
    elif check_files and edl.audio.source in has_audio and not has_audio[edl.audio.source]:
        problems.append(f"audio.source '{edl.audio.source}' has no audio track")
    else:
        sound_ok = True
    if official:
        for key, src in edl.sources.items():
            if src.kind != "official":
                problems.append(f"source '{key}' is a fan clip: an official highlight is made only from the festival's "
                                "official cameras; a fan's footage belongs in a fan edit (purpose fan_edit)")

    if official:
        if edl.audio.near_stem is not None:
            problems.append("audio.near_stem must be empty in an official highlight: it is the sound near a fan's phone, "
                            "and an official highlight has no fan recording")
    elif edl.audio.near_stem is None and any(s.audio.near_gain_db != 0 for s in edl.segments):
        problems.append("near_gain_db is set but audio.near_stem is missing: run SENT on the fan clip first")
    elif edl.audio.near_stem is not None and check_files:
        stem = resolve(edl.audio.near_stem, root)
        if not stem.exists():
            problems.append(f"audio.near_stem: file not found: {edl.audio.near_stem}")
        elif sound_ok and edl.audio.source in durations:
            d_stem, d_fan = probe(str(stem))["duration"], durations[edl.audio.source]
            if abs(d_stem - d_fan) > STEM_DURATION_TOLERANCE_S:
                problems.append(f"audio.near_stem lasts {d_stem:.2f} s but the fan clip lasts {d_fan:.2f} s: "
                                "it must be SENT's output for this exact clip")

    for i, s in enumerate(edl.segments, 1):
        src = edl.sources.get(s.source)
        if src is None:
            problems.append(f"segment {i}: source '{s.source}' is not declared in sources")
            continue
        if s.in_s < 0:
            problems.append(f"segment {i}: in_s ({s.in_s}) cannot be negative")
        if s.out_s <= s.in_s:
            problems.append(f"segment {i}: out_s ({s.out_s}) must be after in_s ({s.in_s})")
            continue
        dur = durations.get(s.source)
        if dur is not None and s.out_s > dur + 1e-3:
            problems.append(f"segment {i}: out_s ({s.out_s}) is past the end of {src.path} ({dur:.2f} s)")
        if not SPEED_RANGE[0] <= s.speed <= SPEED_RANGE[1]:
            problems.append(f"segment {i}: speed {s.speed} is outside {SPEED_RANGE[0]}-{SPEED_RANGE[1]}")
            continue
        length = segment_frames(s, out.fps) / out.fps
        if length < MIN_SEGMENT_S - 1e-9:
            problems.append(f"segment {i}: lasts {length:.2f} s in the clip; the minimum is {MIN_SEGMENT_S} s")
        if not s.reason.strip():
            problems.append(f"segment {i}: reason is empty; every cut needs a reason for the edit report")
        if not GAIN_RANGE_DB[0] <= s.audio.gain_db <= GAIN_RANGE_DB[1]:
            problems.append(f"segment {i}: audio.gain_db {s.audio.gain_db} is outside {GAIN_RANGE_DB[0]}..{GAIN_RANGE_DB[1]} dB")
        if not NEAR_GAIN_RANGE_DB[0] <= s.audio.near_gain_db <= NEAR_GAIN_RANGE_DB[1]:
            problems.append(f"segment {i}: audio.near_gain_db {s.audio.near_gain_db} is outside "
                            f"{NEAR_GAIN_RANGE_DB[0]}..{NEAR_GAIN_RANGE_DB[1]} dB")
        if official and s.audio.near_gain_db != 0:
            problems.append(f"segment {i}: audio.near_gain_db must be 0 in an official highlight: there is no sound near "
                            "a fan's phone to raise or lower")
        if sound_ok:
            a = fan_audio_start(edl, s)
            rec_len = durations.get(edl.audio.source)
            if a < -1e-3 or (rec_len is not None and a + length > rec_len + 1e-3):
                rec = f"0-{rec_len:.2f} s" if rec_len is not None else "from 0 s"
                if official:
                    problems.append(f"segment {i}: camera '{edl.audio.source}' was not recording at that moment of the "
                                    f"concert (its sound is needed at {a:.2f}-{a + length:.2f} s, its recording is {rec}); "
                                    "the sound of an official highlight is that camera's own, under every segment")
                else:
                    problems.append(f"segment {i}: the fan was not recording at that moment of the concert (it needs fan audio "
                                    f"{a:.2f}-{a + length:.2f} s, the recording is {rec}); GLOW never invents sound")

    # another camera next to the fan's sound only makes sense if SYNC is sure where both sit on the concert timeline
    unsure = {k for k, src in edl.sources.items() if src.sync_status in ("unsure", "not_found")}
    cutaways = [i for i, s in enumerate(edl.segments, 1) if s.source in edl.sources and s.source != edl.audio.source]
    if cutaways and (edl.audio.source in unsure or any(edl.segments[i - 1].source in unsure for i in cutaways)):
        which = sorted({edl.audio.source} & unsure | {edl.segments[i - 1].source for i in cutaways} & unsure)
        problems.append(f"segments {', '.join(map(str, cutaways))} show another camera, but SYNC is not sure where "
                        f"{', '.join(which)} sits in the concert: the picture could show another moment than the sound. "
                        + (f"Use only '{edl.audio.source}' for this clip" if official
                           else "Use only the fan's own footage for this clip"))

    m = compute_metrics(edl)
    if m["duration_s"] > out.max_duration_s + 1e-9:
        problems.append(f"the clip lasts {m['duration_s']:.2f} s, longer than max_duration_s ({out.max_duration_s} s)")
    if not official and m["fan_pov_ratio"] < MIN_FAN_POV:     # official highlights have no fan footage by design
        problems.append(f"fan footage is {m['fan_pov_ratio']:.0%} of the clip; it must be at least {MIN_FAN_POV:.0%} (CLAUDE.md 4.2)")

    for j, o in enumerate(edl.overlays, 1):
        if o.end_s <= o.start_s:
            problems.append(f"overlay {j}: end_s ({o.end_s}) must be after start_s ({o.start_s})")
        if o.start_s < 0 or o.end_s > m["duration_s"] + 1 / out.fps:
            problems.append(f"overlay {j}: {o.start_s}-{o.end_s} s is outside the clip (0-{m['duration_s']:.2f} s)")
        if isinstance(o, TextOverlay):
            if not o.text.strip():
                problems.append(f"overlay {j}: text is empty")
            elif len(o.text) > MAX_TEXT_CHARS:
                problems.append(f"overlay {j}: text has {len(o.text)} characters; keep it under {MAX_TEXT_CHARS}")
    return problems


def main() -> None:
    args = sys.argv[1:]
    if args[:1] == ["schema"]:
        print(json.dumps(EDL.model_json_schema(), indent=2))
        return
    if len(args) == 2 and args[0] == "check":
        data = load(args[1])
        problems = validate(data)
        if not problems:
            print(f"OK  {args[1]}" + ("  (official highlight)" if parse(data).purpose == OFFICIAL_HIGHLIGHT else ""))
            print(json.dumps(compute_metrics(parse(data)), indent=2))
            return
        print(f"{len(problems)} problem(s) in {args[1]}:")
        for p in problems:
            print(f"  - {p}")
        sys.exit(1)
    sys.exit("usage: python -m glow.edl check <edl.json> | python -m glow.edl schema")


if __name__ == "__main__":
    main()
