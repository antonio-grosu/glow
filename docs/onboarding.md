# Start here: your first day on GLOW

This page gets you from zero to "the tests pass on my laptop" and shows how the backend fits together.
Read it top to bottom once. If a step does not work, see the "Problems" section at the end, then ask in the team chat.

## 1. What GLOW is (2 minutes)

GLOW turns a fan's shaky concert video from Beach, Please! / NIBIRU into a clip that looks edited by the festival,
keeping the fan's real emotion. A chain of small "agents" does it:

```
fan clip ──> SYNC ──> SENT ──> POW ──> HOOK ──> EDL ──> renderer ──> final clip ──> verify
             where in   where the  what is   the best    the edit  ffmpeg            frame-by-frame and
             the concert fan feels seen,     moment      as JSON                     sample-by-sample checks
             it was     something  cut on    first, with
                                   the beat  a caption
```

Then read in [CLAUDE.md](../CLAUDE.md):
- sections 1–4: the product and its rules (emotion first, the fan's footage is the spine, **nothing is faked**, privacy);
- section 5: what each agent does, with measured results;
- section 6: the EDL format;
- section 11: how we work. The most important rule: **nothing is "done" until it is verified.**

## 2. Branches: which one to start from

Nothing is merged yet. Each step of the work is a branch built on the previous one, with its own pull request (PR):

```
main                          the empty repo skeleton (GitHub's main does not even have that yet)
 └─ design/ae-universe-studio PR #1  the web app UI (React + Three.js, in web/)
     └─ backend/edl-render    PR #2  Docker, EDL format + validator, renderer, checker   (backend step 1)
         └─ backend/sync      PR #3  SYNC: where a clip sits in the concert                (backend step 2)
             └─ backend/sent  PR #4  SENT: the fan's emotion + mix plan                   (backend step 3)
                 ├─ backend/sent-yamnet PR #6  YAMNet and hybrid classifiers in SENT     (a teammate)
                 └─ backend/pow PR #5  POW + the first automatic edit (python -m glow.run) (backend step 4)
                     └─ backend/hook PR #7  HOOK: the strongest moment first + caption        (backend step 5)  <- newest
```

**Always start from the newest branch** (today `backend/hook`) and open your PR **against that branch**, not
against `main`, so your PR shows only your changes. (Exception: the YAMNet work in SENT starts from `backend/sent`, as
[sent-yamnet.md](sent-yamnet.md) says; it does not need POW.)

```bash
git clone https://github.com/antonio-grosu/glow.git && cd glow # first time only (the repo is private: ask to be added)
git fetch origin
git checkout -b backend/<your-topic> origin/backend/hook
# ... work, commit ...
git push -u origin backend/<your-topic>
gh pr create --base backend/hook      # or on github.com: "base: backend/hook"
```

The PRs are merged in order (#1, then #2, ...). After a merge, GitHub moves the next PR's base to `main`; if it
does not, change it with "Edit" next to the PR title.

## 3. Set up your laptop (20 minutes, once)

You only install **Docker**. Python, ffmpeg and every library live inside the Docker image, so they are identical on
every laptop and on the server.

1. **Install Docker.** Mac: [Docker Desktop](https://www.docker.com/products/docker-desktop/); pick "Apple chip" on an
   M1–M4 Mac. Open it once and leave it running. Linux: Docker Engine + the compose plugin.
2. **Build the image** in the repo folder (first time: a few minutes, downloads ~1.5 GB):
   ```bash
   docker compose build
   ```
3. **Check it:**
   ```bash
   docker compose run --rm glow python -m glow.doctor
   ```
   Every line must say `OK`, except `footage`, which says `WARN` until step 4.

`docker compose run --rm glow <command>` runs one command inside a fresh container and removes the container
afterwards. The repo folder is shared with it, so it reads and writes your files. Every Python command in these docs
starts like that.

## 4. Get the test footage (not in git)

The test videos are a synthetic concert: 6 fan phones and 3 official cameras, about 83 MB. They are too big for git,
so a teammate sends them as one archive.

- **Whoever has them** (the files are in `footage/fans` and `footage/official`) creates the archive from the repo
  folder:
  ```bash
  tar czf ~/glow-footage.tgz footage/fans/*.mp4 footage/official/*.mp4
  ```
  or `scripts/package_footage.sh` (checks the cameras `footage/metadata.json` names are there, writes
  `~/glow-footage-<date>.tgz` and lists it). A server needs the same archive, unpacked in its repo folder.
- **You** copy `glow-footage.tgz` into your repo folder and unpack it there:
  ```bash
  tar xzf glow-footage.tgz
  docker compose run --rm glow python -m glow.doctor               # footage: OK, 6 fan clips, 3 official cameras
  docker compose run --rm glow python scripts/sent_ground_truth.py  # rebuilds the clean voices SENT's tests compare against
  ```

`footage/metadata.json` (what GLOW may know) and `footage/ground_truth.json` (the true answers, **only** for tests;
agents never read it) are already in git.

## 5. Run the tests

```bash
docker compose run --rm glow pytest            # ~190 tests, about 4 minutes
docker compose run --rm glow pytest -m slow    # SYNC on a 1-hour reference, every phone end to end, a 2-minute clip (~2.5 min)
```

Everything must pass before you open a PR. Tests that need the footage are **skipped**, not failed, when it is missing.
The reason is printed at the end, so read the summary line.

## 6. How the backend is organised

| File | What it does |
|---|---|
| `glow/edl.py` | The EDL: the edit as JSON (which clip, from when to when, layout, gains, texts). `validate()` enforces the product rules (fan footage ≥ 60%, the soundtrack is always the fan's own recording, no CCTV, ...). `python -m glow.edl check <edl.json>` |
| `glow/render.py` | EDL → mp4 with one ffmpeg call. `python -m glow.render demo/fan_01.edl.json` |
| `glow/verify.py` | Checks a rendered clip against its sources: every sampled frame is the exact source frame, the sound is within 1 ms, plus gains, clicks, loudness and clipping. `python -m glow.verify <edl.json> <final.mp4>` |
| `glow/agents/sync.py` | SYNC: finds where a fan clip sits in the concert from its sound (rhythm fingerprint + GCC-PHAT). `python -m glow.agents.sync <clip>` |
| `glow/agents/sent.py` | SENT: removes the concert to get the sound near the phone (`near.wav`), measures it every 0.5 s, classifies screams / singing / talking / cheering, ranks peaks, plans the mix. `python -m glow.agents.sent <clip>`, `--eval` |
| `glow/agents/pow.py` | POW: picks the part of the clip worth posting (from beat to beat) and what is seen at every moment: the fan's view, the stage cam over a blocked view, the drone / crowd cam at a drop, slow motion on the scream. Writes the EDL. `python -m glow.agents.pow <clip>` |
| `glow/agents/hook.py` | HOOK: puts 1–2 s of the strongest moment at the start (a flash-forward) with a Romanian "POV: …" caption made only from measured facts. `python -m glow.agents.hook <clip>` |
| `glow/music.py`, `glow/look.py` | POW's two measurements: beats + drops heard in the concert's sound (`python -m glow.music <file>`); is the fan's picture usable, frame by frame: shake, blocked, dark (`python -m glow.look <clip>`) |
| `glow/orchestrator.py`, `glow/run.py` | GLOW: runs SYNC → SENT → POW → HOOK, validates, renders and checks. `python -m glow.run <clip>` |
| `glow/overlays.py`, `fonts.py`, `media.py`, `doctor.py`, `api.py` | Captions and logo, fonts, ffmpeg helpers, the environment check, the web API (upload a clip, follow its agents live, fetch the results) |
| `scripts/` | One-off tools: the test footage, SENT's ground truth, the end-to-end demos (`sync_demo_edl.py`, `sent_demo_edl.py`) |
| `tests/` | pytest. `sync_cases.py` and `look_cases.py` build the hard cases (noise, cheap phone, 1-hour reference; a dark, blocked, violently shaken or flashing picture) |
| `web/` | The web app UI ([web/README.md](../web/README.md)); talks to `glow/api.py` through Vite's proxy |

Every agent writes its result to `runs/<id>/` (JSON + a debug plot). `runs/` is not in git. To see the whole chain
working at once:

```bash
docker compose run --rm glow python -m glow.run footage/fans/fan_01.mp4      # SYNC -> SENT -> POW -> HOOK -> EDL -> render -> verify
```

Open `runs/<folder it printed>/pow.png` to see why POW cut where it did, and watch `final.mp4`.

## 7. Rules of the repo

- **Verify before you say it works.** Run it, open the JSON, look at the plot, listen to the clip, and report how
  you checked. If something could not be checked, say so.
- **Nothing is faked.** We raise or lower sounds that are in the fan's recording; we never add any. No generated
  footage of real people. Anything simulated is labelled as simulated.
- **Privacy.** No face recognition, no identifying who speaks, no CCTV.
- **No big files in git:** no videos or audio (`.gitignore` already blocks them), no model files.
- **New Python library?** Add it to `requirements.txt` with an exact version (`==`), run `docker compose build`, and
  check that it installs on Apple-chip Macs too (it needs a `linux aarch64` wheel on PyPI).
- **Keep code readable:** short docstrings. The jury may get a live code walkthrough.

## 8. Problems

| Symptom | Fix |
|---|---|
| `Cannot connect to the Docker daemon` | Docker Desktop is not running: open it. |
| Tests say `skipped ... no test footage` | Step 4. |
| `test_sent` tests skipped: `no clean voice/music` | `docker compose run --rm glow python scripts/sent_ground_truth.py` |
| The first SENT run takes ~5 s longer | librosa compiles some code the first time; it is cached in `runs/cache/numba`. |
| Everything is ~2× slower than the numbers in the docs | Laptop on battery or in power-saving mode. |
| Linux: files in `runs/` belong to root | `export UID; export GID=$(id -g)` before `docker compose ...` (only if `id -u` is not 1000). |
| `docker compose build` fails on a Mac after adding a library | That library has no `linux aarch64` wheel for Python 3.12: pick another version or another library. |
