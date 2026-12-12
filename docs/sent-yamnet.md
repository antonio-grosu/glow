# Task: try YAMNet in SENT

**Goal:** find out whether a pre-trained sound model (Google's **YAMNet**) recognises the fan's screams, singing,
talking and cheering better than the hand-written rules SENT uses today. The decision is made **on numbers**, with
the same evaluation command for both.

Read [onboarding.md](onboarding.md) first. You need the setup, the footage, the ground truth and passing tests
before you start.

Status of this page (2026-12-08):
- **Checked:** steps 1–3 were run; for step 4.2 the package's wheels were checked on PyPI; for step 4.3 both links
  answer and the file size is right; every YAMNet class name used in step 4.4 is in the class map.
- **Not done yet:** installing LiteRT, downloading the model, and steps 4.4–6. The code in step 4.4 is a starting
  point and **has not been run**: check every line.

---

## 1. What SENT does today (5 minutes)

`glow/agents/sent.py`, run on one fan clip:

1. **Removes the concert.** SYNC knows what the speakers played at every moment; SENT subtracts it from the phone's
   recording. What is left is **the sound near the phone**: the fan and the people around them. It is saved as
   `near.wav`, the input YAMNet will listen to.
2. **Measures** that sound every 0.5 s (a "bin"): loudness, pitch, how voiced, syllable rhythm, ...
3. **Classifies** each bin with a function from `CLASSIFIERS` in `sent.py`. Today only `"rules"` exists. It returns,
   for every bin, a score from 0 to 1 for each of `scream`, `singing`, `speech`, `cheering`. A bin gets a label when
   its best score is ≥ 0.5.
4. Turns the labels into events, peaks (for the hook) and a mix plan.

**Your job is step 3 only:** add a `"yamnet"` classifier. Everything before and after it stays as it is.

See it working, and look at `runs/.../sent.png`, the debug plot:

```bash
docker compose run --rm glow python -m glow.agents.sent footage/fans/fan_01.mp4
```

## 2. The contract your classifier must follow

```python
def classify_yamnet(bins: list[dict], sound: dict) -> list[dict]:
    ...
```

- **`bins`:** one dict per 0.5 s. `bins[i]["t"]` is when bin *i* starts, in seconds from the start of the clip. The
  other keys are the rules' measurements; you may ignore them.
- **`sound`:** a dict with these keys:
  - `"near"`: numpy float32, mono, 48 kHz. The sound near the phone (concert removed).
  - `"phone"`: the raw recording.
  - `"sr"`: 48000.
  - `"step"`: 0.5.
  - `"separation"`: `False` if SYNC was not sure. In that case `"near"` is just the raw recording.
- **Return value:** a list as long as `bins`. Each element is a dict with **exactly** the keys `scream`, `singing`,
  `speech`, `cheering`, each a float from 0 to 1. `analyse()` raises a clear error if you return anything else.

A working example of a classifier plugged in this way (a fake one that hears a scream wherever the near sound is
loud) is `test_a_new_classifier_plugs_in` in `tests/test_sent.py`.

## 3. The baseline you have to beat

Command:

```bash
docker compose run --rm glow python -m glow.agents.sent --eval                      # rules (today)
docker compose run --rm glow python -m glow.agents.sent --eval --classifier yamnet  # yours, once it exists
```

Result of the rules on the 6 synthetic phones (2026-12-08):

```
fan     screams found/true   onset err ms false singing IoU speech IoU cheer IoU               top peak  SDR near/raw
fan_01          2/2              [10, 10]     0        0.99       0.91      0.25          scream 19.46s      13.1/3.2
fan_02          2/2              [10, 10]     0        0.99          -      0.27          scream 17.46s      12.0/2.2
fan_03          1/1                  [20]     0        0.72          -      0.00           scream 8.47s      7.4/-3.4
fan_04          1/1                  [20]     0        0.94          -      0.00           scream 8.47s      7.5/-3.1
fan_05          1/1                  [20]     0        0.94          -      0.00           scream 8.47s      10.7/0.4
fan_06          1/1                  [20]     0        0.94          -      0.00           scream 8.47s      11.7/1.2
```

How to read it:
- **screams found/true:** how many real screams were found.
- **onset err ms:** how far the detected start is from the real start.
- **false:** screams that did not happen. This must stay **0**: inventing emotion breaks the "nothing is faked" rule.
- **IoU:** overlap between what was found and the truth. 1 = perfect, 0 = nothing in common.
- **top peak:** the strongest moment. It should be the scream at the second drop.
- **SDR:** how close `near.wav` is to the clean voice. It does not depend on the classifier.

**Weak spot to attack:** cheering (IoU ≤ 0.27), plus anything on real voices (see step 6).

**Important:** the voices in the test footage are **synthetic** (generated tones and noise). YAMNet was trained on
real recordings, so it may do *worse* on them than on real people. A poor score here is not the final word; step 6 is.

## 4. Step by step

### 4.1 Your branch

```bash
git fetch origin
git checkout -b backend/sent-yamnet origin/backend/sent
```

### 4.2 Add the runtime: LiteRT (the successor of TensorFlow Lite)

YAMNet comes as a `.tflite` file, and the small runtime for it is the pip package **`ai-edge-litert`**. Do not install
full TensorFlow (~600 MB).

- Checked on PyPI on 2026-12-08: version **2.4.1** has Python 3.12 wheels for `manylinux_2_27_x86_64`
  (Linux / servers) and `manylinux_2_27_aarch64` (Docker on Apple-chip Macs). It needs `numpy>=1.23.2`; we have
  2.5.5.
- Add this line to `requirements.txt`:
  ```
  ai-edge-litert==2.4.1
  ```
- Rebuild and check:
  ```bash
  docker compose build
  docker compose run --rm glow python -c "from ai_edge_litert.interpreter import Interpreter; print('LiteRT OK')"
  ```

### 4.3 Get the model (about 4 MB) and its class names

Two files go into `models/yamnet/`. They are **not** committed: `.gitignore` already blocks `models/**/*.tflite`.

| File | Where from |
|---|---|
| `yamnet.tflite` (4,126,810 bytes) | https://huggingface.co/litert-community/MediaPipe-AudioClassifier-YAMNet/resolve/main/yamnet.tflite (the page says it is byte-identical to Google's official file) |
| `yamnet_class_map.csv` (521 rows: index, mid, display_name) | https://raw.githubusercontent.com/tensorflow/models/master/research/audioset/yamnet/yamnet_class_map.csv |

```bash
mkdir -p models/yamnet
curl -L -o models/yamnet/yamnet.tflite https://huggingface.co/litert-community/MediaPipe-AudioClassifier-YAMNet/resolve/main/yamnet.tflite
curl -L -o models/yamnet/yamnet_class_map.csv https://raw.githubusercontent.com/tensorflow/models/master/research/audioset/yamnet/yamnet_class_map.csv
ls -l models/yamnet        # yamnet.tflite must be 4126810 bytes
```

YAMNet is under the Apache 2.0 licence, so it is fine to use in the demo.

**Look at the model before writing code.** This is the most common place to go wrong:

```bash
docker compose run --rm glow python -c "
from ai_edge_litert.interpreter import Interpreter
it = Interpreter(model_path='models/yamnet/yamnet.tflite'); it.allocate_tensors()
print('input ', it.get_input_details()[0]['shape'], it.get_input_details()[0]['dtype'])
print('output', it.get_output_details()[0]['shape'], it.get_output_details()[0]['dtype'])"
```

What we expect, from Google's docs:
- **input:** 15600 float32 samples = 0.975 s of **16 kHz** mono audio, values between −1 and 1;
- **output:** 521 scores from 0 to 1, one per AudioSet class, in the same order as the CSV.

If you see something else (another length, `int8`, several outputs), write it down and adapt step 4.4.

### 4.4 Write the classifier: `glow/agents/sent_yamnet.py`

Starting point (**not run yet**):

```python
"""SENT classifier using YAMNet (Google; AudioSet, 521 sound classes), listening to the sound near the phone."""
from __future__ import annotations

import csv
from functools import cache
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parent.parent.parent
MODEL = ROOT / "models" / "yamnet" / "yamnet.tflite"
CLASS_MAP = ROOT / "models" / "yamnet" / "yamnet_class_map.csv"
SR = 16000
WINDOW = 15600                    # what the model takes: 0.975 s at 16 kHz

# Which AudioSet classes count as which SENT label. All these names were checked in yamnet_class_map.csv
# (display_name column, 2026-12-08); _model() raises if one is missing, so a typo cannot silently score 0.
# Not in YAMNet (do not add): "Male singing", "Female singing", "Male speech, man speaking", "Female speech, ...".
GROUPS = {
    "scream": ["Screaming", "Shout", "Yell", "Children shouting"],
    "singing": ["Singing", "Choir", "Chant", "Child singing"],
    "speech": ["Speech", "Conversation", "Narration, monologue", "Hubbub, speech noise, speech babble"],
    "cheering": ["Cheering", "Applause", "Clapping", "Crowd", "Whoop"],
}
# YAMNet's scores are not on the same scale as the rules' scores: a clear scream may only reach 0.3.
# SCALE[t] is the YAMNet score that should count as "sure" (1.0); calibrate it with --eval (step 4.6).
SCALE = {"scream": 0.3, "singing": 0.3, "speech": 0.3, "cheering": 0.3}


@cache
def _model():
    from ai_edge_litert.interpreter import Interpreter

    if not MODEL.exists():
        raise FileNotFoundError(f"{MODEL} is missing: see docs/sent-yamnet.md step 4.3")
    it = Interpreter(model_path=str(MODEL))
    it.allocate_tensors()
    names = [row["display_name"] for row in csv.DictReader(CLASS_MAP.open())]
    missing = [n for group in GROUPS.values() for n in group if n not in names]
    if missing:
        raise ValueError(f"not in yamnet_class_map.csv: {missing}")
    return it, {t: [names.index(n) for n in group] for t, group in GROUPS.items()}


def _scores(audio16: np.ndarray, center_s: float) -> np.ndarray:
    """YAMNet's 521 scores for the 0.975 s of audio centred on center_s (zero-padded at the clip's edges)."""
    it, _ = _model()
    start = int(round(center_s * SR)) - WINDOW // 2
    window = np.zeros(WINDOW, np.float32)
    lo, hi = max(0, start), min(len(audio16), start + WINDOW)
    if hi > lo:
        window[lo - start:hi - start] = audio16[lo:hi]
    inp, out = it.get_input_details()[0], it.get_output_details()[0]
    it.set_tensor(inp["index"], window.reshape(inp["shape"]))
    it.invoke()
    return it.get_tensor(out["index"]).reshape(-1)


def classify_yamnet(bins: list[dict], sound: dict) -> list[dict]:
    """One YAMNet window per 0.5 s bin, centred on it; each SENT label = the best score of its AudioSet classes."""
    import librosa

    audio16 = librosa.resample(sound["near"], orig_sr=sound["sr"], target_sr=SR).astype(np.float32)
    _, groups = _model()
    result = []
    for b in bins:
        s = _scores(audio16, b["t"] + sound["step"] / 2)
        result.append({t: float(min(1.0, s[idx].max() / SCALE[t])) for t, idx in groups.items()})
    return result
```

Then register it in `glow/agents/sent.py`, right after the `CLASSIFIERS = {...}` line. The import sits inside the
function, so people without the model or LiteRT can still run everything else:

```python
def _yamnet(bins, sound):
    from glow.agents.sent_yamnet import classify_yamnet      # needs ai-edge-litert and models/yamnet/
    return classify_yamnet(bins, sound)


CLASSIFIERS["yamnet"] = _yamnet
```

### 4.5 First run

```bash
docker compose run --rm glow python -m glow.agents.sent footage/fans/fan_01.mp4 --classifier yamnet
```

Open `runs/sent_fan_01_<time>/sent.png`: panel 2 now shows YAMNet's scores.

### 4.6 Calibrate and evaluate

1. **See what YAMNet says on each true label.** For every bin, print the raw best score of each group next to the
   true label from `footage/ground_truth.json` (`"sent"` → events). `glow/agents/sent.py` → `evaluate()` shows how to
   load the truth. Pick each `SCALE[t]` between the scores of bins that really are `t` and bins that are not. This is
   how the rules' thresholds were chosen.
2. **Run the evaluation and compare with the table in step 3:**
   ```bash
   docker compose run --rm glow python -m glow.agents.sent --eval --classifier yamnet
   ```
3. **Try a mix.** One option is `scream = max(rules, yamnet)`, or YAMNet only for cheering, where the rules are weak.
   A third classifier, `"hybrid"`, is just another entry in `CLASSIFIERS`.
4. **Check the hard cases too:** a cheap phone, and noise as loud as the music. `tests/test_sent.py` has
   `test_cheap_phone` and `test_very_noisy_recording_invents_nothing`. Run them with your classifier by copying them
   with `classifier="yamnet"` into a new `tests/test_sent_yamnet.py` that skips when `models/yamnet/yamnet.tflite`
   is missing:
   ```python
   pytestmark = pytest.mark.skipif(not MODEL.exists(), reason="no YAMNet model: docs/sent-yamnet.md step 4.3")
   ```
5. **Timing:** add how long YAMNet adds per 24 s clip. It must stay well under SENT's 10 s budget.

### 4.7 Make the environment check aware of it (optional, nice)

In `glow/doctor.py`, add a `WARN` line `YAMNet model: not found (only needed for --classifier yamnet)` when the files
are missing.

## 5. What to deliver (your PR, base `backend/sent`)

- `glow/agents/sent_yamnet.py`, the registration in `sent.py`, `requirements.txt`, `tests/test_sent_yamnet.py`.
- In the PR description:
  - the `--eval` table for `rules`, `yamnet` and `hybrid` (if you made one), side by side;
  - the time per clip;
  - your recommendation;
  - **what you could not check.**
- All existing tests still pass: `docker compose run --rm glow pytest`.
- Checked on a Mac (Docker builds `linux/arm64` there) **and**, if you can, on Linux. Say which.
- Do not change `"rules"` or the thresholds in `sent.py` in this PR. Keep the comparison fair.

## 6. The real test: real voices

The synthetic voices only tell part of the story. The team will record real voices on phones: screaming at the drop,
singing the chorus, talking, 10–20 s each. These recordings are also what the demo audio needs. Mixed onto the test
concert at known moments, they give a ground truth with real voices. When they exist, run both classifiers on them;
that result should decide.

## Glossary

| Word | Meaning |
|---|---|
| bin | a 0.5 s slice of the clip; SENT scores every bin |
| near sound / `near.wav` | the phone's recording minus the concert: the fan and the people around |
| reference | the official camera's sound; SYNC aligns the clip to it, SENT subtracts it |
| IoU | intersection over union: overlap of detected vs true time ranges (1 = identical) |
| onset | the moment an event starts |
| SDR | signal-to-distortion ratio: how close an estimate is to the clean signal, in dB (higher = better) |
| peak | a strong moment, ranked; HOOK will open the clip with the first one |
| mix plan | how much to raise / lower the near sound in each moment (scream +4 dB, talking −8 dB) |
| AudioSet | Google's set of 2 million labelled YouTube sound clips that YAMNet was trained on |
