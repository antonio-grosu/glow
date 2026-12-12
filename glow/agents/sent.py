"""SENT agent: where the fan feels something (screams, sings, talks, cheers), the peaks, and the mix plan.

    python -m glow.agents.sent footage/fans/fan_01.mp4 [--run runs/<id>] [--classifier rules]
    python -m glow.agents.sent --eval [--classifier rules]      # score against footage/ground_truth.json

How:
  1. separation   SYNC tells us what the speakers played at every moment (an official camera's sound). Per frequency
                  we estimate how the phone colours that sound and subtract it (plus a Wiener mask). What is left is
                  the sound near the phone: the fan's voice and the people around them ("near"). Like echo
                  cancellation in a video call: you know what was played, so you remove it from what was recorded.
  2. measurements 100 values per second, summarised per 0.5 s: how loud "near" is (vs the clip's usual level and vs
                  the music), pitch and how voiced it is (pYIN), how steady the pitch is, syllable rhythm (3-8 Hz),
                  how noise-like it is (spectral flatness), and the clip's energy.
  3. classifier   rules on those numbers (CLASSIFIERS["rules"]); a model (YAMNet on near.wav) can be added with the
                  same interface and compared with --eval.
  4. results      events with 10 ms edges, peaks ranked for HOOK/POW, a mix plan for the near sound (scream +4 dB,
                  singing +3 dB, nearby talking -8 dB; the concert is never touched) and a slow-motion suggestion.
Nothing is added: the mix plan only raises or lowers sound that is already in the fan's recording (CLAUDE.md 4.3).
Writes runs/<run_id>/sent.json (same keys the web app reads), sent.png and near.wav.
"""
from __future__ import annotations

import json
import sys
import time
from datetime import datetime
from pathlib import Path

import numpy as np
from scipy.io import wavfile
from scipy.ndimage import uniform_filter1d

from glow import refcache
from glow.media import decode_audio, show_path

ROOT = Path(__file__).resolve().parent.parent.parent
SR = 48000
N_FFT, HOP = 2048, 512            # separation STFT (43 ms / 11 ms)
H_SMOOTH_S = 3.0                  # the phone's colouring of the concert is estimated over 3 s windows
FS, FHOP = 16000, 160             # measurements at 100 values per second
FRAME_RATE = FS / FHOP
STEP = 0.5                        # summaries per 0.5 s (the format the web app reads)
TYPES = ("scream", "singing", "speech", "cheering")
PEAK_WEIGHT = {"scream": 1.0, "singing": 0.8, "cheering": 0.6}     # talking is never a peak
MIX_DB = {"scream": 4.0, "singing": 3.0, "speech": -8.0}             # gain on the near sound
NOISY_NEAR_DB = 0.0               # near sound louder than the concert most of the time: a noisy recording (measured:
                                  # clean clips -9..-11 dB, cheap phone -3..-5, pink noise as loud as the clip +5..+9)
MIX_REASON = {"scream": "fan's own scream lifted", "singing": "fan singing the chorus lifted",
              "speech": "nearby talking lowered"}


# ------------------------------------------------------------------ 1. separation
def reference_window(ref_path: str | Path, offset_s: float, n: int, cached: bool = True) -> np.ndarray:
    """What the speakers played during the clip: n samples of the reference from offset_s on, zeros where the clip
    starts before the reference or runs past its end. cached=True reads it from glow/refcache.py (decoded once per
    30 s chunk, whoever's clip needs it)."""
    start = max(0.0, offset_s)
    if cached:
        ref = refcache.get(ref_path, "audio48k", start, offset_s + n / SR)["y"]
    else:
        ref = decode_audio(ref_path, SR, start=start, dur=n / SR)
    lead = int(round((start - offset_s) * SR))                           # clip starts before the reference
    ref = np.concatenate([np.zeros(lead, np.float32), ref])[:n]
    return np.pad(ref, (0, n - len(ref)))


def separate(phone: np.ndarray, concert_ref: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    """(near, music): what the phone recorded beyond the speakers, and the speakers as the phone heard them."""
    import librosa

    y = librosa.stft(phone, n_fft=N_FFT, hop_length=HOP)
    x = librosa.stft(concert_ref, n_fft=N_FFT, hop_length=HOP)
    win = max(1, int(H_SMOOTH_S * SR / HOP))
    cross = y * np.conj(x)
    sxy = uniform_filter1d(cross.real, win, axis=1) + 1j * uniform_filter1d(cross.imag, win, axis=1)
    h = sxy / (uniform_filter1d(np.abs(x) ** 2, win, axis=1) + 1e-10)   # how the phone colours each frequency
    music = h * x
    near = y - music
    p_near, p_music = np.abs(near) ** 2, np.abs(music) ** 2
    near = near * np.sqrt(p_near / (p_near + p_music + 1e-12))           # Wiener mask: less concert leaking through
    return (librosa.istft(near, hop_length=HOP, length=len(phone)).astype(np.float32),
            librosa.istft(music, hop_length=HOP, length=len(phone)).astype(np.float32))


# ------------------------------------------------------------------ 2. measurements
def measure(near: np.ndarray, music: np.ndarray, phone: np.ndarray) -> tuple[dict, list[dict]]:
    """Frame measurements (100/s) and their per-0.5 s summaries."""
    import librosa

    n16 = librosa.resample(near, orig_sr=SR, target_sr=FS)
    m16 = librosa.resample(music, orig_sr=SR, target_sr=FS)
    p16 = librosa.resample(phone, orig_sr=SR, target_sr=FS)
    f0, voiced, _ = librosa.pyin(n16, fmin=70, fmax=1100, sr=FS, frame_length=1024, hop_length=FHOP)
    rms = lambda s: librosa.feature.rms(y=s, frame_length=640, hop_length=FHOP)[0]  # noqa: E731
    near_db = 20 * np.log10(rms(n16) + 1e-6)
    music_db = 20 * np.log10(rms(m16) + 1e-6)
    phone_rms = rms(p16)
    flat = librosa.feature.spectral_flatness(y=n16, n_fft=1024, hop_length=FHOP)[0]
    n = min(len(near_db), len(music_db), len(f0), len(flat), len(phone_rms))
    frames = {"near_db": near_db[:n], "music_db": music_db[:n], "f0": f0[:n], "voiced": voiced[:n],
              "flat": flat[:n], "phone_rms": phone_rms[:n], "baseline_db": float(np.median(near_db[:n]))}

    per_bin = int(STEP * FRAME_RATE)
    n_bins = int(round(len(phone) / SR / STEP))
    peak_rms = max(float(phone_rms.max()), 1e-9)
    bins = []
    for b in range(n_bins):
        a, z = b * per_bin, min((b + 1) * per_bin, n)
        if a >= n:
            break
        v = frames["voiced"][a:z]
        fv = frames["f0"][a:z][v & ~np.isnan(frames["f0"][a:z])]
        semis = 12 * np.log2(fv / 440.0) if len(fv) else np.array([])
        c = (a + z) // 2
        env = 10 ** (frames["near_db"][max(0, c - per_bin): c + per_bin] / 20)       # 1 s around the bin
        spec = np.abs(np.fft.rfft(env - env.mean())) ** 2
        fr = np.fft.rfftfreq(len(env), 1 / FRAME_RATE)
        syl = float(spec[(fr >= 3) & (fr <= 8)].sum() / (spec[(fr >= 0.5) & (fr <= 20)].sum() + 1e-12))
        bins.append({
            "t": round(b * STEP, 3),
            "lvl": float(np.mean(frames["near_db"][a:z]) - frames["baseline_db"]),   # near vs its usual level
            "near_vs_music": float(np.mean(frames["near_db"][a:z] - frames["music_db"][a:z])),
            "voiced": float(np.mean(v)),
            "f0": float(np.median(fv)) if len(fv) else 0.0,
            "pitch_spread": float(np.std(semis)) if len(fv) > 3 else 9.0,       # semitones; singing holds notes
            "syllables": syl,                                                    # share of 3-8 Hz rhythm
            "flatness": float(np.mean(frames["flat"][a:z])),
            "energy": float(np.sqrt(np.mean(frames["phone_rms"][a:z] ** 2)) / peak_rms),
        })
    return frames, bins


# ------------------------------------------------------------------ 3. classifiers
def _ramp(x: float, a: float, b: float) -> float:
    """0 below a, 1 above b, linear in between (a > b gives the reverse)."""
    return float(np.clip((x - a) / (b - a), 0.0, 1.0))


def _band(x: float, lo0: float, lo1: float, hi0: float, hi1: float) -> float:
    return min(_ramp(x, lo0, lo1), 1.0 - _ramp(x, hi0, hi1))


def classify_rules(bins: list[dict], sound: dict) -> list[dict]:
    """Scores 0..1 per 0.5 s from the measurements only (`sound` is not needed here). Thresholds placed between the
    measured values of each true label on the synthetic footage (--eval prints the result); see CLAUDE.md section 5."""
    out = []
    for b in bins:
        not_voiced = 1 - _ramp(b["voiced"], 0.2, 0.4)
        # loud, high and voiced (or simply much louder than the music: a rough scream may have no clear pitch)
        scream = _ramp(b["lvl"], 3, 8) * max(_ramp(b["f0"], 350, 500) * _ramp(b["voiced"], 0.2, 0.5),
                                             _ramp(b["near_vs_music"], -1, 3))
        # voiced, in a singing range, holding notes
        singing = (_ramp(b["voiced"], 0.3, 0.6) * _band(b["f0"], 110, 140, 380, 450)
                   * (1 - _ramp(b["pitch_spread"], 1.5, 3.0)) * (1 - scream))
        # syllable rhythm, above the usual level, not noise-like, no held pitch
        speech = (not_voiced * _ramp(b["lvl"], -1, 1.5) * _ramp(b["syllables"], 0.45, 0.58)
                  * (1 - _ramp(b["flatness"], 0.08, 0.1)) * (1 - scream))
        # noise-like burst above the usual level (the weakest rule: cheering is also in the speakers' sound)
        cheering = (not_voiced * _ramp(b["lvl"], -2, 0) * _ramp(b["flatness"], 0.09, 0.105)
                    * (1 - speech) * (1 - scream))
        out.append({"scream": scream, "singing": singing, "speech": speech, "cheering": cheering})
    return out


# A classifier is a function (bins, sound) -> one dict per bin with a 0..1 score for each of TYPES.
#   bins   the per-0.5 s measurements from measure() (bins[i]["t"] is the start of bin i, in clip seconds)
#   sound  {"near": the sound near the phone (concert removed), "phone": the raw recording, "sr": 48000,
#           "step": 0.5, "separation": False if SYNC was not sure (then "near" is the raw recording)}
# Add one by putting it in this dict; `python -m glow.agents.sent --eval --classifier <name>` scores it against the
# ground truth. docs/sent-yamnet.md walks through adding YAMNet.
CLASSIFIERS = {"rules": classify_rules}


def _yamnet(bins: list[dict], sound: dict) -> list[dict]:
    """YAMNet on the near sound; imported here so SENT runs without ai-edge-litert or models/yamnet/."""
    from glow.agents.sent_yamnet import classify_yamnet

    return classify_yamnet(bins, sound)


def _hybrid(bins: list[dict], sound: dict) -> list[dict]:
    """Rules for screams and singing, YAMNet for talking and cheering (each where it scored better with --eval)."""
    from glow.agents.sent_yamnet import classify_yamnet

    return [{**rules, "speech": yamnet["speech"], "cheering": yamnet["cheering"]}
            for rules, yamnet in zip(classify_rules(bins, sound), classify_yamnet(bins, sound), strict=True)]


CLASSIFIERS["yamnet"] = _yamnet
CLASSIFIERS["hybrid"] = _hybrid


# ------------------------------------------------------------------ 4. events, peaks, plans
def events_from(scores: list[dict], frames: dict, duration: float) -> list[dict]:
    """Merge consecutive 0.5 s bins with the same label into events; sharpen their edges to 10 ms using the level of
    the near sound (where it crosses halfway between its usual level and the event's loudest moment)."""
    labels = []
    for s in scores:
        best = max(TYPES, key=lambda k: s[k])
        labels.append(best if s[best] >= 0.5 else None)
    events, i = [], 0
    while i < len(labels):
        if labels[i] is None:
            i += 1
            continue
        j = i
        while j + 1 < len(labels) and labels[j + 1] == labels[i]:
            j += 1
        typ = labels[i]
        start, end = i * STEP, min((j + 1) * STEP, duration)
        score = float(np.mean([scores[k][typ] for k in range(i, j + 1)]))
        if typ != "cheering":
            start, end = _sharpen(frames, start, end)
        events.append({"type": typ, "start": start, "end": end, "score": score})
        i = j + 1
    # one event per moment: same-type events that touch (or are < 0.5 s apart after sharpening) become one
    merged: list[dict] = []
    for e in sorted(events, key=lambda e: e["start"]):
        prev = next((m for m in reversed(merged) if m["type"] == e["type"]), None)
        if prev and e["start"] <= prev["end"] + STEP:
            d0, d1 = prev["end"] - prev["start"], e["end"] - e["start"]
            prev["score"] = (prev["score"] * d0 + e["score"] * d1) / max(d0 + d1, 1e-9)
            prev["end"] = max(prev["end"], e["end"])
        else:
            merged.append(dict(e))
    return [{**e, "start": round(e["start"], 2), "end": round(e["end"], 2), "score": round(e["score"], 3)} for e in merged]


def _sharpen(frames: dict, start: float, end: float) -> tuple[float, float]:
    lvl = frames["near_db"]
    a, z = int(start * FRAME_RATE), int(end * FRAME_RATE)
    if z <= a:
        return start, end
    thr = frames["baseline_db"] + 0.5 * (float(lvl[a:z].max()) - frames["baseline_db"])
    lo = max(0, a - int(STEP * FRAME_RATE))
    hi = min(len(lvl), z + int(STEP * FRAME_RATE))
    above = np.where(lvl[lo:hi] >= thr)[0]
    if not len(above):
        return start, end
    return (lo + above[0]) / FRAME_RATE, (lo + above[-1] + 1) / FRAME_RATE


def rank_peaks(events: list[dict]) -> list[dict]:
    """The moments worth opening with or cutting around, strongest first. Longer is stronger, up to 1.5 s."""
    peaks = []
    for e in events:
        if e["type"] not in PEAK_WEIGHT:
            continue
        dur = e["end"] - e["start"]
        strength = PEAK_WEIGHT[e["type"]] * e["score"] * (0.7 + 0.3 * min(1.0, dur / 1.5))
        peaks.append({"type": e["type"], "t": e["start"], "end": e["end"], "strength": round(strength, 3)})
    return sorted(peaks, key=lambda p: -p["strength"])


def plan_mix(events: list[dict]) -> list[dict]:
    return [{"start": e["start"], "end": e["end"], "near_gain_db": MIX_DB[e["type"]], "reason": MIX_REASON[e["type"]]}
            for e in events if e["type"] in MIX_DB]


def plan_speed(peaks: list[dict]) -> list[dict]:
    """Suggest slow motion on the first second of the strongest scream if it lasts at least 1 s (POW decides)."""
    top = peaks[0] if peaks else None
    if top and top["type"] == "scream" and top["end"] - top["t"] >= 1.0:
        return [{"start": top["t"], "end": round(top["t"] + 1.0, 2), "speed": 0.5, "reason": "slow motion on the strongest scream"}]
    return []


# ------------------------------------------------------------------ all together
def analyse(clip_path: str | Path, ref_path: str | Path | None, ref_offset_s: float | None,
            classifier: str = "rules") -> tuple[dict, np.ndarray | None, dict]:
    """SENT on one clip. ref_offset_s = where the clip starts inside the reference (from SYNC); None = no reference.
    Returns (result, near sound or None, debug arrays)."""
    t0 = time.perf_counter()
    phone = decode_audio(clip_path, SR)
    duration = len(phone) / SR
    separation = ref_path is not None and ref_offset_s is not None
    if separation:
        near, music = separate(phone, reference_window(ref_path, ref_offset_s, len(phone)))
    else:
        near, music = phone, np.zeros_like(phone)      # no reference: everything counts as near, weaker results
    frames, bins = measure(near, music, phone)
    sound = {"near": near, "phone": phone, "sr": SR, "step": STEP, "separation": separation}
    scores = CLASSIFIERS[classifier](bins, sound)
    if len(scores) != len(bins) or any(set(sc) != set(TYPES) for sc in scores):
        raise ValueError(f"classifier {classifier!r} must return one dict per bin with exactly these keys: {TYPES}")
    near_floor = float(np.median([b["near_vs_music"] for b in bins])) if separation else None
    noisy = near_floor is not None and near_floor > NOISY_NEAR_DB
    if noisy:
        # the noise around the phone drowns talking and cheering: do not label them (and so never duck the noise as
        # "talking"); screams and singing still stand out clearly
        for sc in scores:
            sc["speech"] = sc["cheering"] = 0.0
    events = events_from(scores, frames, duration)
    peaks = rank_peaks(events)
    res = {
        "agent": "SENT", "clip": show_path(clip_path), "duration": round(duration, 3), "step": STEP,
        "method": classifier, "separation": separation,
        "near_floor_db": round(near_floor, 1) if near_floor is not None else None, "noisy": noisy,
        "bins": [{"t": b["t"], "energy": round(b["energy"], 3), **{k: round(s[k], 3) for k in TYPES}}
                 for b, s in zip(bins, scores, strict=True)],
        "events": events,
        "peaks": peaks,
        "mix_plan": plan_mix(events) if separation else [],
        "speed_plan": plan_speed(peaks),
        "measurements": [{k: round(v, 3) for k, v in b.items()} for b in bins],
        "seconds": round(time.perf_counter() - t0, 2),
    }
    if not separation:
        res["note"] = "SYNC was not sure, so the concert could not be removed: results are weaker and nothing is re-mixed"
    elif noisy:
        res["note"] = (f"noisy recording: the sound near the phone is louder than the concert most of the time "
                       f"({near_floor:+.1f} dB); talking and cheering are not labelled")
    return res, (near if separation else None), {"frames": frames, "scores": scores}


def run(clip_path: str | Path, sync: dict | None = None, run_dir: str | Path | None = None,
        classifier: str = "rules", plot: bool = True) -> dict:
    """Entry point for the GLOW orchestrator. Runs SYNC first if its result is not given."""
    from glow.agents import sync as S

    run_dir = Path(run_dir) if run_dir else ROOT / "runs" / f"sent_{Path(clip_path).stem}_{datetime.now():%Y%m%d-%H%M%S}"
    run_dir.mkdir(parents=True, exist_ok=True)
    if sync is None:
        sync = S.run(clip_path, run_dir=run_dir, plot=False)
    ok = sync.get("status") == "ok"
    ref = ROOT / sync["reference"] if ok else None
    res, near, debug = analyse(clip_path, ref, sync.get("ref_offset_s") if ok else None, classifier)
    res["sync"] = {k: sync.get(k) for k in ("status", "master_offset_s", "confidence")}
    if near is not None:
        wavfile.write(run_dir / "near.wav", SR, near)
        res["near_stem"] = show_path(run_dir / "near.wav")
    (run_dir / "sent.json").write_text(json.dumps(res, indent=2, ensure_ascii=False) + "\n")
    if plot:
        _plot(res, debug, run_dir / "sent.png")
    res["_run_dir"] = str(run_dir)
    return res


def summary(res: dict) -> str:
    """One line for the UI / console."""
    count = {t: sum(e["type"] == t for e in res["events"]) for t in TYPES}
    parts = []
    if count["scream"]:
        parts.append(f"{count['scream']} scream{'s' if count['scream'] > 1 else ''}")
    if count["singing"]:
        parts.append("sings the chorus")
    if count["speech"]:
        parts.append("nearby talking lowered" if res["mix_plan"] else "nearby talking")
    if count["cheering"]:
        parts.append("crowd cheering")
    top = res["peaks"][0] if res["peaks"] else None
    tail = f"; strongest: {top['type']} at {top['t']:.2f} s" if top else ""
    return "SENT: " + (", ".join(parts) or "no strong reaction found") + tail


# ------------------------------------------------------------------ debug plot
def _plot(res: dict, debug: dict, path: Path) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    colors = {"scream": "#e5484d", "singing": "#3e9bff", "speech": "#f5a524", "cheering": "#8e8e93"}
    fr = debug["frames"]
    t = np.arange(len(fr["near_db"])) / FRAME_RATE
    fig, ax = plt.subplots(3, 1, figsize=(13, 9), sharex=True)
    ax[0].plot(t, fr["music_db"], lw=0.7, color="#999", label="concert, as the phone heard it")
    ax[0].plot(t, fr["near_db"], lw=0.8, color="#d62728", label="near the phone (fan + people around)")
    ax[0].set(title="1. Sound near the phone, after removing the concert (SYNC + separation)", ylabel="dB")
    ax[0].legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8)
    bt = [b["t"] + STEP / 2 for b in res["bins"]]
    for k in TYPES:
        ax[1].plot(bt, [b[k] for b in res["bins"]], lw=1.4, color=colors[k], label=k)
    ax[1].axhline(0.5, color="#444", lw=0.6, ls="--")
    ax[1].set(title=f"2. Scores per 0.5 s ({res['method']}); label when >= 0.5", ylim=(-0.05, 1.05))
    ax[1].legend(loc="upper left", bbox_to_anchor=(1.01, 1.0), fontsize=8)
    for e in res["events"]:
        ax[2].axvspan(e["start"], e["end"], color=colors[e["type"]], alpha=0.35)
    for i, p in enumerate(res["peaks"][:5]):
        ax[2].annotate(f"#{i + 1} {p['type']} {p['strength']}", (p["t"], 0.85 - 0.15 * i), fontsize=8)
    for m in res["mix_plan"]:
        ax[2].plot([m["start"], m["end"]], [0.1, 0.1], lw=4, color="#19c23c" if m["near_gain_db"] > 0 else "#555")
        ax[2].annotate(f"{m['near_gain_db']:+.0f} dB", (m["start"], 0.15), fontsize=8)
    ax[2].set(title="3. Events, peaks (for HOOK / POW) and the mix plan for the near sound", xlabel="seconds into the clip",
              yticks=[], ylim=(0, 1))
    fig.suptitle(summary(res))
    fig.tight_layout()
    fig.savefig(path, dpi=90)
    plt.close(fig)


# ------------------------------------------------------------------ evaluation against the ground truth
def _iou(a: list[tuple[float, float]], b: list[tuple[float, float]], duration: float) -> float | None:
    if not a and not b:
        return None
    grid = np.arange(0, duration, 0.01)
    ma = np.zeros(len(grid), bool)
    mb = np.zeros(len(grid), bool)
    for s, e in a:
        ma |= (grid >= s) & (grid < e)
    for s, e in b:
        mb |= (grid >= s) & (grid < e)
    union = (ma | mb).sum()
    return float((ma & mb).sum() / union) if union else None


def evaluate(classifier: str = "rules") -> dict:
    """SENT on every synthetic fan clip vs footage/ground_truth.json (reference aligned with the true offsets)."""
    truth = json.loads((ROOT / "footage" / "ground_truth.json").read_text())
    meta = json.loads((ROOT / "footage" / "metadata.json").read_text())
    ref = ROOT / meta["reference_audio"]
    report = {}
    for fan, t in truth["sent"].items():
        clip = ROOT / truth["fans"][fan]["file"]
        res, near, _ = analyse(clip, ref, truth["fans"][fan]["master_offset_s"], classifier)
        dur = res["duration"]
        true_ev, got = t["events"], res["events"]
        row = {"seconds": res["seconds"]}
        ts = [e for e in true_ev if e["type"] == "scream"]
        gs = [e for e in got if e["type"] == "scream"]
        overlaps = lambda g, e: g["start"] < e["end"] and g["end"] > e["start"]  # noqa: E731
        pairs = [(min((g for g in gs if overlaps(g, e)), key=lambda g: abs(g["start"] - e["start"])), e)
                 for e in ts if any(overlaps(g, e) for g in gs)]
        row["screams"] = {"true": len(ts), "found": len(pairs),
                          "onset_err_ms": [round((g["start"] - e["start"]) * 1000) for g, e in pairs],
                          "false": sum(not any(overlaps(g, e) for e in ts) for g in gs)}
        for typ in ("singing", "speech", "cheering"):
            row[typ] = _iou([(e["start"], e["end"]) for e in true_ev if e["type"] == typ],
                            [(e["start"], e["end"]) for e in got if e["type"] == typ], dur)
        row["top_peak"] = res["peaks"][0] if res["peaks"] else None
        if near is not None and (ROOT / t["voice"]).exists():
            _, voice = wavfile.read(ROOT / t["voice"])
            phone = decode_audio(clip, SR)
            row["separation_sdr_db"] = {"near": round(_sdr_active(voice, near), 1), "raw_phone": round(_sdr_active(voice, phone), 1)}
        report[fan] = row
    return report


def _sdr_active(ref: np.ndarray, est: np.ndarray) -> float:
    """Signal-to-distortion ratio of an estimate of the voice, only where the voice is active."""
    n = min(len(ref), len(est))
    ref, est = ref[:n], est[:n]
    w = SR // 10
    energy = np.array([np.sum(ref[i:i + w] ** 2) for i in range(0, n - w, w)])
    act = np.repeat(energy > energy.max() * 1e-3, w)
    ref, est = ref[:len(act)][act], est[:len(act)][act]
    return float(10 * np.log10(np.sum(ref ** 2) / (np.sum((ref - est) ** 2) + 1e-12)))


def _print_eval(report: dict) -> None:
    print(f"{'fan':7s} {'screams found/true':>18s} {'onset err ms':>14s} {'false':>5s} {'singing IoU':>11s} {'speech IoU':>10s} "
          f"{'cheer IoU':>9s} {'top peak':>22s} {'SDR near/raw':>13s} {'sec':>5s}")
    for fan, r in report.items():
        s = r["screams"]
        top = f"{r['top_peak']['type']} {r['top_peak']['t']:.2f}s" if r["top_peak"] else "-"
        fmt = lambda v: "-" if v is None else f"{v:.2f}"  # noqa: E731
        sdr = r.get("separation_sdr_db")
        print(f"{fan:7s} {s['found']:>9d}/{s['true']:<8d} {str(s['onset_err_ms']):>14s} {s['false']:>5d} {fmt(r['singing']):>11s} "
              f"{fmt(r['speech']):>10s} {fmt(r['cheering']):>9s} {top:>22s} "
              f"{(str(sdr['near']) + '/' + str(sdr['raw_phone'])) if sdr else '-':>13s} {r['seconds']:>5}")


def main() -> None:
    args = sys.argv[1:]
    classifier = args[args.index("--classifier") + 1] if "--classifier" in args else "rules"
    if classifier not in CLASSIFIERS:
        sys.exit(f"unknown classifier {classifier!r}; available: {', '.join(CLASSIFIERS)}")
    if "--eval" in args:
        _print_eval(evaluate(classifier))
        return
    if not args or args[0].startswith("-") or not Path(args[0]).is_file():
        sys.exit("usage: python -m glow.agents.sent <clip.mp4> [--run runs/<id>] [--classifier rules] | --eval")
    run_dir = args[args.index("--run") + 1] if "--run" in args else None
    res = run(args[0], run_dir=run_dir, classifier=classifier)
    print(summary(res))
    for m in res["mix_plan"]:
        print(f"  mix {m['start']:6.2f}-{m['end']:6.2f} s  near {m['near_gain_db']:+.0f} dB  ({m['reason']})")
    rd = Path(res["_run_dir"])
    print(f"{res['seconds']} s; details: {show_path(rd / 'sent.json')}, plot: {show_path(rd / 'sent.png')}"
          + (f", near sound: {res['near_stem']}" if res.get("near_stem") else ""))


if __name__ == "__main__":
    main()
