"""SENT classifier using YAMNet (Google; AudioSet, 521 sound classes), listening to the sound near the phone.

Needs ai-edge-litert and models/yamnet/ (docs/sent-yamnet.md step 4.3). Each SENT label is the best YAMNet score
among its AudioSet classes, divided by SCALE[label] so that a "sure" YAMNet score counts as 1."""
from __future__ import annotations

import csv
from functools import cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent.parent
MODEL = ROOT / "models" / "yamnet" / "yamnet.tflite"
CLASS_MAP = ROOT / "models" / "yamnet" / "yamnet_class_map.csv"
SR = 16000
WINDOW = 15600

GROUPS = {
    "scream": ["Screaming", "Shout", "Yell", "Children shouting"],
    "singing": ["Singing", "Choir", "Chant", "Child singing"],
    "speech": ["Speech", "Conversation", "Narration, monologue", "Hubbub, speech noise, speech babble"],
    "cheering": ["Cheering", "Applause", "Clapping", "Crowd", "Whoop"],
}
SCALE = {"scream": 0.062, "singing": 0.008, "speech": 1.17, "cheering": 0.032}


@cache
def _model():
    """The LiteRT interpreter and, per SENT label, the indices of its AudioSet classes."""
    from ai_edge_litert.interpreter import Interpreter

    if not MODEL.exists() or not CLASS_MAP.exists():
        raise FileNotFoundError(f"{MODEL.parent} is incomplete: see docs/sent-yamnet.md step 4.3")
    interpreter = Interpreter(model_path=str(MODEL))
    interpreter.allocate_tensors()
    with CLASS_MAP.open() as f:
        names = [row["display_name"] for row in csv.DictReader(f)]
    missing = [name for group in GROUPS.values() for name in group if name not in names]
    if missing:
        raise ValueError(f"not in {CLASS_MAP.name}: {missing}")
    return interpreter, {label: [names.index(name) for name in group] for label, group in GROUPS.items()}


def _scores(audio16: np.ndarray, center_s: float) -> np.ndarray:
    """YAMNet's 521 scores for the 0.975 s of audio centred on center_s (zero-padded at the clip's edges)."""
    interpreter, _ = _model()
    start = int(round(center_s * SR)) - WINDOW // 2
    window = np.zeros(WINDOW, np.float32)
    lo, hi = max(0, start), min(len(audio16), start + WINDOW)
    if hi > lo:
        window[lo - start:hi - start] = audio16[lo:hi]
    model_input, model_output = interpreter.get_input_details()[0], interpreter.get_output_details()[0]
    interpreter.set_tensor(model_input["index"], window.reshape(model_input["shape"]))
    interpreter.invoke()
    return interpreter.get_tensor(model_output["index"]).reshape(-1)


def raw_group_scores(bins: list[dict], sound: dict) -> list[dict]:
    """Per bin, the best unscaled YAMNet score of each label's classes (one window centred on the bin)."""
    import librosa

    audio16 = librosa.resample(sound["near"], orig_sr=sound["sr"], target_sr=SR).astype(np.float32)
    _, groups = _model()
    result = []
    for b in bins:
        scores = _scores(audio16, b["t"] + sound["step"] / 2)
        result.append({label: float(scores[indices].max()) for label, indices in groups.items()})
    return result


def classify_yamnet(bins: list[dict], sound: dict) -> list[dict]:
    """SENT classifier: YAMNet's group scores scaled to 0..1 with SCALE."""
    return [{label: min(1.0, score / SCALE[label]) for label, score in raw.items()}
            for raw in raw_group_scores(bins, sound)]
