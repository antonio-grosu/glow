"""The exact ffmpeg commands and render plan the renderer makes for fan edits, without footage or ffmpeg: probe() and
run() are stubbed with fixed answers. tests/test_render.py compares them with tests/golden/fan_edit_render.json,
captured before the official-highlight fixes (272567), so a change meant for official highlights cannot change how a
fan edit (the demo) renders. Two fan edits: demo/fan_01.edl.json, and the same with SENT's near sound.

    python -m tests.fan_render_plan > tests/golden/fan_edit_render.json   # only to accept a deliberate change
"""
from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest

from glow import edl as E
from glow import render as R

ROOT = Path(__file__).resolve().parent.parent
GOLDEN = ROOT / "tests" / "golden" / "fan_edit_render.json"
FAKE_ROOT = Path("/ROOT")
LOG = "Summary:\n  Integrated loudness:\n    I:         -21.3 LUFS\n  True peak:\n    Peak:       -3.4 dBFS\n"


def _probe(path: str) -> dict:
    return {"duration": 26.0, "video": {"width": 1920, "height": 1080, "fps": 30.0, "frame_rate": "30/1",
                                        "constant_fps": True, "duration": 26.0},
            "audio": {"sample_rate": 48000, "channels": 2, "duration": 26.0}}


def fan_edits() -> dict[str, dict]:
    demo = E.load(ROOT / "demo" / "fan_01.edl.json")
    near = copy.deepcopy(demo)
    near["audio"]["near_stem"] = "runs/x/near.wav"
    for k, s in enumerate(near["segments"]):
        s.setdefault("audio", {})["near_gain_db"] = (4.0, 0.0, -8.0)[k % 3]
    return {"demo": demo, "demo_with_near_sound": near}


def capture(mp: pytest.MonkeyPatch) -> dict:
    """{name: {"commands": every ffmpeg command of measure_loudness, "render": build_command's, "plan": its plan}}."""
    calls: list[list[str]] = []
    mp.setattr(R, "probe", _probe)
    mp.setattr(R, "run", lambda cmd: calls.append(list(cmd)) or LOG)
    out = {}
    for name, data in fan_edits().items():
        calls.clear()
        edl = E.parse(data)
        loud = R.measure_loudness(edl, FAKE_ROOT)
        pngs = [Path(f"/OUT/overlay_{j}.png") for j in range(len(edl.overlays))]
        cmd, plan = R.build_command(edl, Path("/OUT/final.mp4"), pngs, loud, FAKE_ROOT)
        tidy = [[re.sub(r"^.*/probe\.m4a$", "<tmp>/probe.m4a", a) for a in c] for c in calls]
        out[name] = {"commands": tidy, "loudness": loud, "render": cmd, "plan": plan}
    return out


if __name__ == "__main__":
    with pytest.MonkeyPatch.context() as mp:
        print(json.dumps(capture(mp), indent=1, ensure_ascii=False))
