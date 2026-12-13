"""ECHO agent, data side: describe every edit with a few features, then show staff which kinds of edit perform.

1. edit_features(edl, hook): what kind of edit a finished clip is. Measured from its EDL (glow.edl.compute_metrics,
   never trusted from the file) and HOOK's result (hook.json): the opening moment, length, average shot length, share
   of official cameras, slow motion, cuts. Each number also gets the bucket the staff panel groups by.
2. Rows: one per clip, the features plus views, shares and festival. Today the only rows are the SIMULATED dataset
   data/echo_mock.csv (scripts/make_echo_mock.py: invented effects, every row simulated=1). Real rows will be finished
   clips whose latest post snapshot comes from TikTok itself; simulated stats never count as real.
3. insights(rows, source, festival, min_n): median views and shares per kind of edit, exactly the JSON of
   GET /api/staff/insights/edits. Medians, not means, so one viral clip does not decide. No completion rate anywhere
   (team decision Q7). Groups with fewer than min_n clips are marked low_sample and never make the headline;
   the headline is a group that beats the average clip, or none.

The features are stored per clip: clips.finish (glow/clips.py) saves them in clips.edit_features when a run finishes,
and the backfill fills the finished clips that have none. ECHO learning from this data (changing POW / HOOK's
parameters) is a later story.

    python -m glow.agents.echo features runs/<run>/
    python -m glow.agents.echo backfill
    python -m glow.agents.echo insights --source simulated [--festival beachplease]
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import statistics
import sys
from fractions import Fraction
from pathlib import Path

from glow import db, festivals, users
from glow import edl as E
from glow.media import show_path

ROOT = Path(__file__).resolve().parent.parent.parent
MOCK_CSV = ROOT / "data" / "echo_mock.csv"
MIN_N = 5
# The headline of one festival's slice of the SIMULATED data needs this many clips in the group and as many outside
# it. The generator gives festivals no effect, so in a slice of 28-276 clips a group of 5-15 headlines on noise
# (kpopdays: "0% official" x1.87, though the invented effect of 0% is 0.85), and a group that is nearly the whole
# slice can only be about x1. Groups are still listed, and low_sample stays n < min_n.
SIMULATED_FESTIVAL_MIN_N = 20
SOURCES = ("real", "simulated")

# Festival ids: the backend's one list of festivals (glow/festivals.py), in its order.
FESTIVALS = tuple(f.id for f in festivals.FESTIVALS)

HOOK_TYPES = ("scream_drop", "scream", "singing_chorus", "singing", "cheering", "none")

# The staff panel's dimensions: key, Romanian label, then (value, Romanian label) per group, in the order shown.
DIMENSIONS: list[tuple[str, str, list[tuple[str, str]]]] = [
    ("hook_type", "Deschiderea", [
        ("scream_drop", "țipătul de la drop"), ("scream", "un țipăt"), ("singing_chorus", "refrenul cântat"),
        ("singing", "cântatul fanului"), ("cheering", "uralele"), ("none", "niciun moment puternic")]),
    ("duration_bucket", "Lungimea clipului", [
        ("≤15 s", "până la 15 s"), ("15–30 s", "15–30 s"), ("30–60 s", "30–60 s"), ("> 60 s", "peste 60 s")]),
    ("cut_len_bucket", "Lungimea medie a cadrului", [
        ("< 1 s", "sub 1 s"), ("1–2 s", "1–2 s"), ("2–4 s", "2–4 s"), ("> 4 s", "peste 4 s")]),
    ("official_bucket", "Imagini oficiale", [("0%", "0%"), ("1–20%", "1–20%"), ("21–40%", "21–40%")]),
    ("slow_motion", "Slow motion", [("true", "cu slow motion"), ("false", "fără slow motion")]),
]
DIMENSION_KEYS = [key for key, _, _ in DIMENSIONS]


class UnknownFestival(ValueError):
    """The festival filter names no festival we know."""


# ------------------------------------------------------------------ 1. features of one edit
# A value on a boundary goes to the lower bucket ("≤15 s", "1–2 s" up to and including 2 s), except where the label
# says "<": 1.0 s is already "1–2 s".
def duration_bucket(s: float) -> str:
    return "≤15 s" if s <= 15 else "15–30 s" if s <= 30 else "30–60 s" if s <= 60 else "> 60 s"


def cut_len_bucket(s: float) -> str:
    return "< 1 s" if s < 1 else "1–2 s" if s <= 2 else "2–4 s" if s <= 4 else "> 4 s"


def official_bucket(ratio: float) -> str:
    """0% only with no official frame at all. A finished edit is at least 60% fan (validator rule), so at most 40%."""
    if ratio <= 0:
        return "0%"
    if ratio <= 0.20:
        return "1–20%"
    if ratio <= 0.40:
        return "21–40%"
    raise ValueError(f"official footage is {ratio:.0%} of the clip: a finished edit has at most 40%")


def edit_features(edl: dict | E.EDL, hook: dict | None) -> dict:
    """What kind of edit this is. edl: the final EDL (edit.edl.json); hook: HOOK's result (hook.json), or None when
    the run had no HOOK step. A shot is a run of picture without a cut (a gain change or slow motion inside one shot
    is not a cut, see compute_metrics)."""
    edl = E.parse(edl)
    m = E.compute_metrics(edl)
    opened = bool(hook and hook.get("hook"))
    kind = hook["moment"]["kind"] if opened else "none"
    if kind not in HOOK_TYPES:
        raise ValueError(f"unknown kind of opening moment: {kind!r}")
    avg_shot = round(m["duration_s"] / (m["cuts"] + 1), 3)
    official = round(1 - m["fan_pov_ratio"], 3) if m["duration_s"] else 0.0
    return {
        "hook_type": kind,
        "caption_template": hook["caption"]["template"] if opened and hook.get("caption") else None,
        "duration_s": m["duration_s"],
        "duration_bucket": duration_bucket(m["duration_s"]),
        "avg_shot_s": avg_shot,
        "cut_len_bucket": cut_len_bucket(avg_shot),
        "official_ratio": official,
        "official_bucket": official_bucket(official),
        "slow_motion": any(s.speed < 1 for s in edl.segments),
        "cuts": m["cuts"],
    }


def features_from_run(run_dir: str | Path) -> dict | None:
    """edit_features of a run folder's finished edit (edit.edl.json + hook.json): what clips.finish stores and the
    backfill fills. None when the run is not a finished edit, so a loop over runs/ can skip it:
    edit.edl.json or hook.json is missing (the run stopped before HOOK), glow.json exists and does not say ok (the
    render or its checks failed), or the EDL breaks an edit rule (E.validate without opening the videos: the
    orchestrator writes edit.edl.json before it validates)."""
    run_dir = Path(run_dir)
    edl_path, hook_path, report_path = (run_dir / name for name in ("edit.edl.json", "hook.json", "glow.json"))
    if not (edl_path.exists() and hook_path.exists()):
        return None
    if report_path.exists() and json.loads(report_path.read_text()).get("ok") is not True:
        return None
    edl = json.loads(edl_path.read_text())
    if E.validate(edl, check_files=False):
        return None
    return edit_features(edl, json.loads(hook_path.read_text()))


def run(run_dir: str | Path) -> dict:
    """Writes a run's edit features to echo.json (edit_features null if it is not a finished edit), for debugging.

    The orchestrator does not call it: the features are stored per clip by clips.finish (glow/clips.py) when a run
    finishes, and backfill() fills the clips that finished before that."""
    run_dir = Path(run_dir)
    res = {"agent": "ECHO", "run_dir": show_path(run_dir), "edit_features": features_from_run(run_dir)}
    (run_dir / "echo.json").write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n")
    return res


def backfill() -> dict[str, int]:
    """Fill clips.edit_features from the run folders of finished, ok clips that have none (clips that finished before
    clips.finish stored them). Idempotent: a filled clip is not read again. Counts:
    - filled;
    - skipped: the run folder is not a finished edit (features_from_run gives None), so the clip stays NULL;
    - unreadable: the run folder is gone, or a file in it cannot be read (the reason goes to stderr)."""
    counts = {"filled": 0, "skipped": 0, "unreadable": 0}
    conn = db.connect()
    rows = conn.execute("SELECT id, run_dir FROM clips WHERE status = 'finished' AND ok = 1 AND edit_features IS NULL"
                        " AND kind != 'choir'"   # BE-24: a CHOIR run is the festival's clip, not a fan's edit
                        f" AND {users.real_account('clips.user_id')} ORDER BY created_at, id").fetchall()   # BE-31
    for row in rows:
        run_dir = Path(row["run_dir"]) if Path(row["run_dir"]).is_absolute() else ROOT / row["run_dir"]
        try:
            if not run_dir.is_dir():
                raise FileNotFoundError(f"no run folder {show_path(run_dir)}")
            features = features_from_run(run_dir)
        except Exception as e:      # one broken folder must not stop the others
            print(f"clip {row['id']}: {type(e).__name__}: {e}", file=sys.stderr)
            counts["unreadable"] += 1
            continue
        if features is None:
            counts["skipped"] += 1
            continue
        conn.execute("UPDATE clips SET edit_features = ? WHERE id = ? AND edit_features IS NULL",
                     (json.dumps(features, ensure_ascii=False), row["id"]))
        counts["filled"] += 1
    return counts


# ------------------------------------------------------------------ 2. rows
def insight_row(features: dict, views: int, shares: int, festival: str, *, simulated: bool) -> dict:
    """One clip as insights() reads it: its edit's buckets, its stats, its festival, and whether the stats are
    simulated. Every row says so, so simulated stats can never be counted as real (insights refuses them)."""
    row = {key: features[key] for key in DIMENSION_KEYS}
    for key, _, groups in DIMENSIONS:
        if _value(row[key]) not in {v for v, _ in groups}:
            raise ValueError(f"{key} = {row[key]!r} is not one of the panel's groups")
    if festival not in FESTIVALS:
        raise UnknownFestival(festival)
    return {**row, "views": int(views), "shares": int(shares), "festival": festival, "simulated": bool(simulated)}


def load_simulated(path: str | Path = MOCK_CSV) -> list[dict]:
    """The SIMULATED dataset (scripts/make_echo_mock.py) as rows. Refuses any row not marked simulated=1."""
    rows = []
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            if r["simulated"] != "1":
                raise ValueError(f"{path}: row {r['clip_id']} is not marked simulated=1")
            features = {
                "hook_type": r["hook_type"],
                "duration_bucket": duration_bucket(float(r["duration_s"])),
                "cut_len_bucket": cut_len_bucket(float(r["cut_len_s"])),
                "official_bucket": official_bucket(float(r["official_ratio"])),
                "slow_motion": r["slow_motion"] == "1",
            }
            rows.append(insight_row(features, int(r["views"]), int(r["shares"]), r["festival"], simulated=True))
    return rows


# ------------------------------------------------------------------ 3. insights
def _value(v) -> str:
    """A feature as the panel names its group: booleans become "true" / "false"."""
    return ("true" if v else "false") if isinstance(v, bool) else str(v)


def _median(values: list[int]) -> int:
    """Median, rounded to a whole number (half up)."""
    return math.floor(statistics.median(values) + 0.5)


def _ratio(a: int, b: int) -> float:
    """a / b to 2 decimals, half up (as the web app's Math.round(x * 100) / 100): 45000 / 40000 -> 1.13. Exact
    fractions, so a ratio that is exactly on a half never depends on float error."""
    return math.floor(Fraction(a * 100, b) + Fraction(1, 2)) / 100


def insights(rows: list[dict], source: str, festival: str | None = None, min_n: int = MIN_N) -> dict:
    """Median views and shares per kind of edit (the contract of GET /api/staff/insights/edits).

    vs_overall = the group's median views / the median views of all clips, both as shown, to 2 decimals (half up).
    headline = the group with the largest vs_overall among those with n >= min_n, and only if it is above 1 (it beats
    the average clip); otherwise None. On a tie, the first in panel order wins (DIMENSIONS: dimension, then group).
    For the simulated source filtered to one festival, the headline also needs SIMULATED_FESTIVAL_MIN_N clips in the
    group and as many outside it.
    Groups without clips are left out; no clips at all gives overall None, no dimensions and no headline.
    Every row's `simulated` flag must match the source (ValueError otherwise): simulated stats never count as real."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}, not {source!r}")
    if festival is not None and festival not in FESTIVALS:
        raise UnknownFestival(festival)
    wrong = sum(r.get("simulated") is not (source == "simulated") for r in rows)
    if wrong:
        raise ValueError(f"{wrong} row(s) are not labelled {source}: simulated stats never count as real, "
                         "and real ones are never shown as simulated")
    rows = [r for r in rows if festival is None or r["festival"] == festival]
    out = {"source": source, "simulated": source == "simulated", "festival": festival, "n_clips": len(rows),
           "min_n": min_n, "overall": None, "dimensions": [], "headline": None}
    if not rows:
        return out

    all_views = _median([r["views"] for r in rows])
    out["overall"] = {"median_views": all_views, "median_shares": _median([r["shares"] for r in rows])}
    for key, label, values in DIMENSIONS:
        groups = []
        for value, group_label in values:
            members = [r for r in rows if _value(r[key]) == value]
            if not members:
                continue
            views = _median([r["views"] for r in members])
            groups.append({"value": value, "label": group_label, "n": len(members), "median_views": views,
                           "median_shares": _median([r["shares"] for r in members]),
                           "vs_overall": _ratio(views, all_views) if all_views else None,
                           "low_sample": len(members) < min_n})
        out["dimensions"].append({"key": key, "label": label, "groups": groups})

    lo, hi = min_n, len(rows)                                  # how many clips the headline group may have
    if source == "simulated" and festival:
        lo, hi = max(min_n, SIMULATED_FESTIVAL_MIN_N), len(rows) - SIMULATED_FESTIVAL_MIN_N
    for d in out["dimensions"]:
        for g in d["groups"]:
            if not lo <= g["n"] <= hi or g["vs_overall"] is None or g["vs_overall"] <= 1:
                continue
            if out["headline"] is None or g["vs_overall"] > out["headline"]["vs_overall"]:
                out["headline"] = {"dimension": d["key"], "value": g["value"], "vs_overall": g["vs_overall"]}
    return out


# ------------------------------------------------------------------ CLI
def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    f = sub.add_parser("features", help="the edit features of a finished run")
    f.add_argument("run_dir", type=Path)
    sub.add_parser("backfill", help="store the edit features of finished, ok clips that have none")
    i = sub.add_parser("insights", help="median views and shares per kind of edit (the staff endpoint's JSON)")
    i.add_argument("--source", choices=SOURCES, default="simulated")
    i.add_argument("--festival", choices=FESTIVALS)
    i.add_argument("--min-n", type=int, default=MIN_N)
    i.add_argument("--csv", type=Path, default=MOCK_CSV, help="the simulated dataset")
    a = ap.parse_args(argv)

    if a.cmd == "backfill":
        db.migrate()   # the tables exist even if the API never ran (as python -m glow.users does)
        n = backfill()
        print(f"backfill: {n['filled']} filled, {n['skipped']} skipped (not a finished edit), {n['unreadable']} unreadable")
        return
    if a.cmd == "features":
        out = features_from_run(a.run_dir)
        if out is None:
            print(f"{a.run_dir} is not a finished edit (see features_from_run): no features", file=sys.stderr)
    elif a.source == "simulated":
        out = insights(load_simulated(a.csv), "simulated", a.festival, a.min_n)
    else:
        print("real rows come from the clips table (BE-04) with TikTok stats (BE-07): none here yet", file=sys.stderr)
        out = insights([], "real", a.festival, a.min_n)
    print(json.dumps(out, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
