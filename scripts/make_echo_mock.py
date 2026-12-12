"""SIMULATED performance data for ECHO: data/echo_mock.csv. Every number in it is invented.

    docker compose run --rm glow python scripts/make_echo_mock.py --rows 600 --seed 7

There are no real posts yet, so the staff panel "Ce funcționează" (US-11) shows this dataset, always labelled
SIMULAT (CLAUDE.md principle 5). The same seed always writes the same file.

One row per imaginary GLOW clip: its edit (the features echo.edit_features measures) and its views and shares.
- What kind of edits there are (invented shares of the 600):
  - opening moment: scream at the drop 24%, scream 20%, chorus sung 22%, singing 15%, cheering 13%, none 6%;
  - length: up to 15 s 31%, 15-30 s 41%, 30-60 s 22%, over 60 s 6%;
  - average shot: under 1 s 10%, 1-2 s 42%, 2-4 s 37%, over 4 s 11% (never longer than the clip);
  - official cameras: 0% in 24%, 1-20% in 50%, 21-40% in 26% (a finished edit is at least 60% fan);
  - slow motion: in 35% of the clips that open with a scream (POW slows the scream down), 15% of the others;
  - festival: Beach, Please! 45%, Galaxia 12%, Nebula X 10%, Rock Days 8%, Stardust 8%, Zilele Mării 7%,
    Retrograde 6%, KPOP Days 4% (the same shares as the web app's mock).
- The effects, INVENTED: median views = BASE_VIEWS x one factor per feature below, times random noise (log-normal,
  sigma 0.75, so a few clips go viral). The festival has no effect.
  - opening moment: scream at the drop 1.40, scream 1.15, chorus sung 1.08, singing 0.88, cheering 0.78, none 0.50;
  - length: up to 15 s 1.12, 15-30 s 1.08, 30-60 s 0.80, over 60 s 0.45;
  - average shot: under 1 s 0.72, 1-2 s 1.22, 2-4 s 0.95, over 4 s 0.60;
  - official cameras: 0% 0.85, 1-20% 1.12, 21-40% 0.97;
  - slow motion: 1.05.
- Shares: 1.3% of the views, times log-normal noise (sigma 0.35).
- completion_rate stays empty: completion rate is never shown (team decision Q7). simulated is 1 on every row.
"""
from __future__ import annotations

import argparse
import csv
import math
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from glow.agents import echo  # noqa: E402

HEADER = ["clip_id", "cut_len_s", "official_ratio", "hook_type", "views", "completion_rate", "shares", "simulated",
          "duration_s", "slow_motion", "festival"]
BASE_VIEWS = 30_000
VIEWS_SIGMA = 0.75
SHARE_RATE, SHARES_SIGMA = 0.013, 0.35

# value: (share of the clips, invented views factor)
HOOK = {"scream_drop": (0.24, 1.40), "scream": (0.20, 1.15), "singing_chorus": (0.22, 1.08), "singing": (0.15, 0.88),
        "cheering": (0.13, 0.78), "none": (0.06, 0.50)}
# bucket: (share, factor, range of seconds or of the official ratio drawn inside it)
DURATION = {"≤15 s": (0.31, 1.12, (6.0, 15.0)), "15–30 s": (0.41, 1.08, (15.1, 30.0)),
            "30–60 s": (0.22, 0.80, (30.1, 60.0)), "> 60 s": (0.06, 0.45, (60.1, 180.0))}
CUT_LEN = {"< 1 s": (0.10, 0.72, (0.5, 0.99)), "1–2 s": (0.42, 1.22, (1.0, 2.0)),
           "2–4 s": (0.37, 0.95, (2.01, 4.0)), "> 4 s": (0.11, 0.60, (4.01, 8.0))}
OFFICIAL = {"0%": (0.24, 0.85, (0.0, 0.0)), "1–20%": (0.50, 1.12, (0.01, 0.20)), "21–40%": (0.26, 0.97, (0.21, 0.40))}
SLOW_MOTION_SHARE = {"scream": 0.35, "other": 0.15}
SLOW_MOTION_FACTOR = 1.05
FESTIVAL_SHARE = {"beachplease": 0.45, "galaxia": 0.12, "nebulax": 0.10, "rockdays": 0.08, "stardust": 0.08,
                  "zilelemarii": 0.07, "retrograde": 0.06, "kpopdays": 0.04}


def _pick(rng: random.Random, table: dict) -> str:
    keys = list(table)
    return rng.choices(keys, weights=[v[0] if isinstance(v, tuple) else v for v in table.values()])[0]


def make_row(rng: random.Random, n: int) -> dict:
    """One imaginary clip: draw its edit, then its views and shares from the invented effects."""
    hook = _pick(rng, HOOK)
    lo, hi = DURATION[_pick(rng, DURATION)][2]
    duration = round(rng.uniform(lo, hi), 1)
    lo, hi = CUT_LEN[_pick(rng, CUT_LEN)][2]
    cut_len = round(rng.uniform(lo, min(hi, duration)), 2)
    lo, hi = OFFICIAL[_pick(rng, OFFICIAL)][2]
    official = round(rng.uniform(lo, hi), 3)
    slow = rng.random() < SLOW_MOTION_SHARE["scream" if hook in ("scream_drop", "scream") else "other"]
    festival = _pick(rng, FESTIVAL_SHARE)

    # the factors are looked up from the values as written, so the CSV's buckets and the effects always agree
    factor = (HOOK[hook][1] * DURATION[echo.duration_bucket(duration)][1] * CUT_LEN[echo.cut_len_bucket(cut_len)][1]
              * OFFICIAL[echo.official_bucket(official)][1] * (SLOW_MOTION_FACTOR if slow else 1.0))
    views = max(50, round(BASE_VIEWS * factor * math.exp(rng.gauss(0, VIEWS_SIGMA))))
    shares = round(views * SHARE_RATE * math.exp(rng.gauss(0, SHARES_SIGMA)))
    return {"clip_id": f"sim_{n:04d}", "cut_len_s": f"{cut_len:.2f}", "official_ratio": f"{official:.3f}",
            "hook_type": hook, "views": views, "completion_rate": "", "shares": shares, "simulated": 1,
            "duration_s": f"{duration:.1f}", "slow_motion": int(slow), "festival": festival}


def make(rows: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    return [make_row(rng, n) for n in range(1, rows + 1)]


def write(path: Path, rows: list[dict]) -> None:
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=HEADER, lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description="SIMULATED performance data for ECHO (invented effects)")
    ap.add_argument("--rows", type=int, default=600)
    ap.add_argument("--seed", type=int, default=7)
    ap.add_argument("--out", type=Path, default=ROOT / "data" / "echo_mock.csv")
    a = ap.parse_args(argv)
    write(a.out, make(a.rows, a.seed))
    print(f"wrote {a.rows} SIMULATED rows to {a.out}")


if __name__ == "__main__":
    main()
