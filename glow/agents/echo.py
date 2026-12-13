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

4. propose(insights): ECHO learns (BE-27). Per edit setting (glow/style_params.py) the best group of its dimension, by
   vs_overall, among those that could make the headline (n >= min_n, as many outside it for a simulated festival slice)
   and beat the average clip; its bucket becomes the setting's value (tables below), with one Romanian sentence of
   evidence that names the slice (source, festival), labelled SIMULAT for simulated data. A setting with no such group
   keeps today's value and says so. A group under min_n never drives a value. shot_beats is never proposed (NOT_LEARNED).
   ECHO only proposes: a staff member applies (glow/echo_api.py).

The features are stored per clip: clips.finish (glow/clips.py) saves them in clips.edit_features when a run finishes,
and the backfill fills the finished clips that have none.

    python -m glow.agents.echo features runs/<run>/
    python -m glow.agents.echo backfill
    python -m glow.agents.echo insights --source simulated [--festival beachplease]
    python -m glow.agents.echo propose --source simulated [--festival beachplease]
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

from glow import db, festivals, style_params, users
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


# BE-27: which dimension sets which edit setting, and what each group means as a value of it.
SETTING_DIMENSION = {"hook_order": "hook_type", "shot_beats": "cut_len_bucket", "target_duration_s": "duration_bucket",
                     "official_share_at_drop": "official_bucket"}
# Settings ECHO shows the evidence for but never changes. shot_beats: the evidence is the whole clip's average shot
# (duration / (cuts + 1)), mostly the fan's long shots, and a longer or shorter drone shot at a drop does not move it
# (measured: shot_beats 3 made every synthetic phone's average shot longer). A setting that changes the number of cuts
# needs its own card; until then shot_beats stays at today's value in every proposal.
NOT_LEARNED = ("shot_beats",)
# Clip length -> POW's target for its window (the story); the middle of the bucket, leaving room for HOOK's 1-2 s,
# inside the bounds (10-60 s)
TARGET_S_OF = {"≤15 s": 12.0, "15–30 s": 22.0, "30–60 s": 45.0, "> 60 s": 60.0}
# Official share of the clip -> the most of it official cameras may fill at drops (never filler: no minimum)
OFFICIAL_SHARE_OF = {"0%": 0.0, "1–20%": 0.20, "21–40%": 0.40}
# What today's rule (version 0) is, for the sentence of a setting that keeps it
TODAY = {"hook_order": "cel mai puternic moment deschide clipul", "shot_beats": "cadrul larg de la drop ține 2 bătăi",
         "target_duration_s": "lungimea o dau momentele fanului",
         "official_share_at_drop": "camerele oficiale iau cel mult 40% din clip, cât lasă regula de 60% fan"}
SETTING_LABEL = {"hook_order": "Deschiderea", "shot_beats": "Lungimea cadrelor",
                 "target_duration_s": "Lungimea clipului", "official_share_at_drop": "Imaginile oficiale de la drop"}


class UnknownFestival(ValueError):
    """The festival filter names no festival we know."""


class NotEnoughData(ValueError):
    """No setting has a group with enough clips that beats the average clip: ECHO has nothing to propose."""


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

    lo, hi = headline_sizes(source, festival, len(rows), min_n)
    for d in out["dimensions"]:
        for g in d["groups"]:
            if not lo <= g["n"] <= hi or g["vs_overall"] is None or g["vs_overall"] <= 1:
                continue
            if out["headline"] is None or g["vs_overall"] > out["headline"]["vs_overall"]:
                out["headline"] = {"dimension": d["key"], "value": g["value"], "vs_overall": g["vs_overall"]}
    return out


def headline_sizes(source: str, festival: str | None, n_clips: int, min_n: int = MIN_N) -> tuple[int, int]:
    """How many clips a group may have to make the headline (or drive a proposal): (lo, hi), both included."""
    if source == "simulated" and festival:
        return max(min_n, SIMULATED_FESTIVAL_MIN_N), n_clips - SIMULATED_FESTIVAL_MIN_N
    return min_n, n_clips


# ------------------------------------------------------------------ 4. proposals (BE-27)
def _times(x: float) -> str:
    """1.4 -> "1,4"; 1.22 -> "1,22"; 2.0 -> "2" (Romanian decimal comma)."""
    return f"{x:.2f}".rstrip("0").rstrip(".").replace(".", ",")


def slice_words(source: str, festival: str | None) -> str:
    """Which clips a proposal learned from, as its sentences say it: "în datele simulate ale festivalului Galaxia"."""
    data = "datele simulate" if source == "simulated" else "datele reale"
    where = f"ale festivalului {festivals.BY_ID[festival].name}" if festival else "din toate festivalurile"
    return f"în {data} {where}"


def _sentence(setting: str, value, best: dict, ins: dict, labels: dict[str, str]) -> str:
    """The evidence for one value, in plain Romanian: from which clips, what performs, how much, on how many clips,
    what changes."""
    tag = f"n = {best['n']}" + (f", {style_params.SIMULATED_LABEL}" if ins["simulated"] else "")
    more = f"au de {_times(best['vs_overall'])} ori mai multe vizualizări decât clipul obișnuit ({tag})"
    where = slice_words(ins["source"], ins["festival"])
    where = where[0].upper() + where[1:]
    label = best["label"]
    if setting == "hook_order":
        order = ", ".join(labels[k] for k in value)
        return (f"{where}, clipurile care încep cu {label} {more}. HOOK deschide întâi cu: {order}; "
                "celelalte momente după, de la cel mai puternic.")
    if setting == "target_duration_s":
        return (f"{where}, clipurile de {label} {more}. POW țintește {_times(value)} s pentru povestea clipului, "
                "crescând doar prin muzică sau emoție, niciodată prin vorbit (HOOK mai adaugă 1–2 s în față).")
    if value == 0:
        return (f"{where}, clipurile fără imagini oficiale {more}. Fără cadre oficiale la drop; camera de scenă apare "
                "doar unde imaginea fanului nu se poate folosi.")
    return (f"{where}, clipurile cu {label} imagini oficiale {more}. Cadrele oficiale de la drop iau cel mult "
            f"{round(value * 100)}% din clip; fanul rămâne cel puțin 60%.")


def _kept_sentence(setting: str, best: dict | None, ins: dict, lo: int, hi: int) -> str:
    """The sentence of a setting that keeps today's value: no group to learn from, or (NOT_LEARNED) no way to act on it."""
    where = slice_words(ins["source"], ins["festival"])
    sizes = (f"cel puțin {lo} în grup și {ins['n_clips'] - hi} în afara lui" if hi < ins["n_clips"]
             else f"cel puțin {lo}")
    none = f"{where} niciun grup cu destule clipuri ({sizes}) nu bate clipul obișnuit"
    if setting in NOT_LEARNED:
        if best:
            tag = f"n = {best['n']}" + (f", {style_params.SIMULATED_LABEL}" if ins["simulated"] else "")
            seen = (f"{where}, clipurile cu cadre de {best['label']} în medie au de {_times(best['vs_overall'])} ori "
                    f"mai multe vizualizări decât clipul obișnuit ({tag}), dar")
        else:
            seen = f"{none}, iar"
        return (f"{SETTING_LABEL[setting]}: {seen} GLOW nu are încă o setare care să scurteze cadrele (cadrul larg de "
                f"la drop nu schimbă lungimea medie a cadrelor), așa că rămâne valoarea de azi: {TODAY[setting]}.")
    return f"{SETTING_LABEL[setting]}: {none}, așa că rămâne regula de azi: {TODAY[setting]}."


def propose(ins: dict) -> dict:
    """ECHO's proposal from insights() (see the module docstring, step 4):
    {"params", "evidence", "simulated", "source", "festival"} (the slice it learned from: festival None = all).

    evidence: one item per setting, {"setting", "value", "groups" (the dimension's groups compared: value, label, n,
    vs_overall, low_sample), "n" and "vs_overall" (of the group that drives the value; null when today's value stays),
    "sentence"}. Raises NotEnoughData when no setting has a group to learn from."""
    lo, hi = headline_sizes(ins["source"], ins["festival"], ins["n_clips"], ins["min_n"])
    dims = {d["key"]: d for d in ins["dimensions"]}
    hook_labels = {v: label for v, label in next(groups for key, _, groups in DIMENSIONS if key == "hook_type")}
    params = dict(style_params.V0)
    evidence = []
    for setting, key in SETTING_DIMENSION.items():
        groups = dims.get(key, {"groups": []})["groups"]
        ok = [g for g in groups if lo <= g["n"] <= hi and g["vs_overall"] is not None and g["vs_overall"] > 1
              and (key != "hook_type" or g["value"] in style_params.HOOK_KINDS)]
        ok.sort(key=lambda g: -g["vs_overall"])            # stable: on a tie, panel order
        compared = [{k: g[k] for k in ("value", "label", "n", "vs_overall", "low_sample")} for g in groups]
        if not ok or setting in NOT_LEARNED:
            evidence.append({"setting": setting, "value": params[setting], "groups": compared, "n": None,
                             "vs_overall": None, "sentence": _kept_sentence(setting, ok[0] if ok else None, ins, lo, hi)})
            continue
        best = ok[0]
        value = {"hook_order": [g["value"] for g in ok], "target_duration_s": TARGET_S_OF.get(best["value"]),
                 "official_share_at_drop": OFFICIAL_SHARE_OF.get(best["value"])}[setting]
        params[setting] = value
        evidence.append({"setting": setting, "value": value, "groups": compared, "n": best["n"],
                         "vs_overall": best["vs_overall"],
                         "sentence": _sentence(setting, value, best, ins, hook_labels)})
    if all(e["n"] is None for e in evidence):
        raise NotEnoughData(f"no group with at least {lo} clips beats the average clip, for any setting "
                            f"({ins['n_clips']} clips, source {ins['source']}"
                            + (f", festival {ins['festival']}" if ins["festival"] else "") + ")")
    return {"params": style_params.check(params), "evidence": evidence, "simulated": ins["simulated"],
            "source": ins["source"], "festival": ins["festival"]}


def rows_for(source: str) -> list[dict]:
    """The rows insights() reads for a source: the SIMULATED dataset, or the real rows (none yet: clips with a linked
    post whose latest snapshot comes from TikTok are not gathered into rows here, see the CLI's message)."""
    if source not in SOURCES:
        raise ValueError(f"source must be one of {SOURCES}, not {source!r}")
    return load_simulated() if source == "simulated" else []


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
    pr = sub.add_parser("propose", help="ECHO's proposal of edit settings, with evidence (nothing is stored or applied)")
    pr.add_argument("--source", choices=SOURCES, default="simulated")
    pr.add_argument("--festival", choices=FESTIVALS)
    a = ap.parse_args(argv)

    if a.cmd == "propose":
        try:
            out = propose(insights(rows_for(a.source), a.source, a.festival))
        except NotEnoughData as e:
            sys.exit(f"not enough data: {e}")
        print(json.dumps(out, indent=2, ensure_ascii=False))
        return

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
