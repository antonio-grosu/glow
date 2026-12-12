"""Check that everything GLOW needs is in place: python -m glow.doctor

Prints one line per check (OK / WARN / ERROR) with how to fix it. Exit code 1 if anything is an ERROR.
"""
from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from dataclasses import asdict, dataclass
from pathlib import Path

from glow import fonts

ROOT = Path(__file__).resolve().parent.parent
FFMPEG_NEEDS = {"encoders": ["libx264", "aac"], "filters": ["loudnorm", "ebur128", "ssim", "afade", "atrim", "overlay"]}


@dataclass
class Check:
    name: str
    status: str  # OK | WARN | ERROR
    detail: str
    fix: str = ""


def _ffmpeg_list(kind: str) -> str:
    return subprocess.run(["ffmpeg", "-hide_banner", f"-{kind}"], capture_output=True, text=True).stdout


def run_checks() -> list[Check]:
    out: list[Check] = []

    v = sys.version_info
    ok = v >= (3, 11)
    out.append(Check("python", "OK" if ok else "ERROR", f"{v.major}.{v.minor}.{v.micro}", "" if ok else "Use the Docker image (Python 3.12)."))

    for tool in ("ffmpeg", "ffprobe"):
        path = shutil.which(tool)
        if not path:
            out.append(Check(tool, "ERROR", "not found", "Run GLOW inside Docker: docker compose run --rm glow ..."))
            continue
        ver = subprocess.run([tool, "-version"], capture_output=True, text=True).stdout.split("\n")[0]
        out.append(Check(tool, "OK", ver.replace(" Copyright", "  (c)").split("  ")[0]))

    if shutil.which("ffmpeg"):
        missing = []
        for kind, names in FFMPEG_NEEDS.items():
            listing = _ffmpeg_list(kind)
            missing += [n for n in names if f" {n} " not in listing]
        out.append(Check("ffmpeg features", "ERROR" if missing else "OK",
                         f"missing: {', '.join(missing)}" if missing else "libx264, aac, loudnorm, ebur128, ssim, afade, atrim, overlay",
                         "Rebuild the image: docker compose build" if missing else ""))

    for label, getter in (("caption font", fonts.bold), ("label font", fonts.semibold)):
        try:
            p = getter()
            gaps = fonts.missing_glyphs(p)
            out.append(Check(label, "ERROR" if gaps else "OK", f"{p.name}" + (f", cannot draw: {gaps}" if gaps else ", Romanian diacritics OK"),
                             "Rebuild the image: docker compose build" if gaps else ""))
        except FileNotFoundError as e:
            out.append(Check(label, "ERROR", str(e), "Rebuild the image: docker compose build"))

    fans = sorted((ROOT / "footage" / "fans").glob("*.mp4"))
    official = sorted((ROOT / "footage" / "official").glob("*.mp4"))
    if fans and official:
        out.append(Check("footage", "OK", f"{len(fans)} fan clips, {len(official)} official cameras"))
    else:
        out.append(Check("footage", "WARN", f"{len(fans)} fan clips, {len(official)} official cameras",
                         "Copy the test footage: docker compose run --rm glow python scripts/use_synthetic_footage.py (see README.md)"))

    runs = ROOT / "runs"
    try:
        runs.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=runs):
            pass
        out.append(Check("runs/ writable", "OK", str(runs)))
    except OSError as e:
        out.append(Check("runs/ writable", "ERROR", str(e), "Check the folder permissions of runs/"))

    return out


def as_dict(checks: list[Check]) -> dict:
    return {"ok": all(c.status != "ERROR" for c in checks), "checks": [asdict(c) for c in checks]}


def main() -> None:
    checks = run_checks()
    width = max(len(c.name) for c in checks)
    for c in checks:
        print(f"{c.status:<5}  {c.name:<{width}}  {c.detail}")
        if c.fix:
            print(f"{'':<5}  {'':<{width}}  -> {c.fix}")
    errors = sum(c.status == "ERROR" for c in checks)
    print("\nAll good." if not errors else f"\n{errors} problem(s) to fix.")
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
