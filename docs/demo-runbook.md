# Demo runbook: what to show, what to click, which backup if it fails

For whoever drives the stage demo. It follows CLAUDE.md §10 step by step, with the same step numbers (CREW, which §10
does not list, is step 4b). Every step says what to click, what the jury should see, how long it takes, and the backup
to show if it fails.

The backups are made by `scripts/make_backups.py` (BE-28). Each one is a real GLOW run, rendered and checked by
`glow.verify` before the demo. Every backup has a **labelled copy** (`demo/backup_<x>.labelled.mp4`). It is the same
clip with **"ÎNREGISTRARE DE REZERVĂ · filmări simulate"** burned in for the whole clip. On stage, always play the
labelled copy. The backups are not in git.

## The honesty rule (read this first)

- A backup is always called a backup: **"înregistrare de rezervă"**. Never say or suggest that it is live.
- The test footage is simulated (made with the synthetic concert), so the backups are simulated too.
  The labelled copy shows "filmări simulate" in the corner, and `demo/backups.json` says `"simulated": true`.
- When you switch to a backup, still say it out loud:
  > „Ce vedeți acum e o înregistrare de rezervă: același GLOW, rulat dinainte pe filmările noastre simulate.”
- CHOIR's backup is made from **6 phones**. Say 6. "Thousands of phones" is the vision, and it is simulated.
- ECHO's numbers are **simulated data**. The panel says `SIMULAT`. Say it.

## Before the show

Do this the day before, and again in the last hour if anything changed in the code. Commit first: the manifest
records whether the code had uncommitted changes.

1. **Make the backups** on the demo laptop, in the repo folder. It takes 2–3 minutes:

   ```bash
   docker compose run --rm -e GLOW_GIT_COMMIT=$(git describe --always --dirty) glow python scripts/make_backups.py
   ```

   The last line must start with `ALL BACKUPS WRITTEN AND CHECKED: solo, choir, crew.` Anything else: see
   [Make the backups again](#make-the-backups-again).
   - **Docker memory:** a render with the agents peaked at about 2.45 GiB in the container. Give the Docker VM at
     least 4 GB (Docker Desktop → Settings → Resources), close the other containers (`docker ps`) and run one
     render at a time. When the VM runs out, ffmpeg is killed (exit -9) and that step is `REFUSED`.
   - **Its timings are real:** a backup keeps the timings of the machine that made it (the manifest entry's `machine`
     and `total_s`, and `events.json`). Nothing rescales them, so a backup made on a busy or slower machine replays
     slowly. If the backups were made anywhere else, re-make them on the demo laptop, with nothing else running.
     `--check` prints how long each run took (`made … in N s`).
2. **Check them** (needs only Python 3.9 or newer, no Docker):

   ```bash
   python3 scripts/make_backups.py --check
   ```

   You want one `OK` line per backup and `BACKUPS OK` at the end, with no `WARNING` about uncommitted code or another
   commit. A `PROBLEM` line says what is wrong and what to do (usually: run make_backups again).
3. **Watch and listen to all three labelled copies**, all the way through, with sound:
   `demo/backup_render.labelled.mp4`, `demo/backup_choir.labelled.mp4`, `demo/backup_crew.labelled.mp4`.
   Write down CHOIR's soundtrack phone and caption for step 4 (the command is there).
4. **Take a screenshot of the ECHO panel** (step 5 below) and save it as `demo/backup_echo.png`.
5. **Copy everything to the server** ([where the copies live](#where-the-copies-live)).
6. **Open the three labelled copies** in the laptop's video player, paused at 0:00, one window each, ready to go
   full screen.
7. **Accounts:** a fan account that has already accepted the terms, and a staff account
   (`docker compose run --rm glow python -m glow.users add-staff --email <email> --name <name>`, README.md). Sign in
   to both, in two browser windows.
8. **The clip to upload:** copy `footage/fans/fan_01.mp4` to the desktop, so it is easy to drag. It is the synthetic
   shaky fan clip (simulated).

## The demo, step by step

The app runs at `http://127.0.0.1:5173` on the laptop (`docker compose up`, then `cd web && npm run dev`), or at
`https://glow.grosu-development.com` on the server. Times were measured on a 16-core Linux laptop, on the synthetic
footage.

| # | Step | Time | Backup (play the labelled copy) |
| --- | --- | --- | --- |
| 0 | Reference recording ready | before the show | none needed (see below) |
| 1 | Upload the raw clip | ~15 s | `demo/backup_render.labelled.mp4` |
| 2 | The agents work live | ~45–60 s | `demo/backup_render.labelled.mp4` |
| 3 | Before / after | ~30 s | `demo/backup_render.labelled.mp4` |
| 4 | CHOIR: one clip from all the phones | ~20 s | `demo/backup_choir.labelled.mp4` |
| 4b | CREW: friends' angles (not in §10) | ~30 s | `demo/backup_crew.labelled.mp4` |
| 5 | ECHO panel | ~30 s | `demo/backup_echo.png` |
| 6 | A backup for every step | — | this table |

`demo/backups.json` uses the same numbers (`demo_step`: `1-3`, `4`, `4b`).

### 0 · The event's reference recording is ready (before going on stage)

- **Click:** staff window → **Evenimente** → the Beach, Please! event must show its recording as ready.
  If not: **Încarcă înregistrarea** and wait until it is ready (the page updates every 5 s).
- **Why:** no fan upload uses the official cameras without it (CLAUDE.md §12).
- **If it cannot be made ready:** uploads still work through the DEMO fallback (`GLOW_DEMO_NO_REFERENCE`,
  docs/deploy.md §2), but the edit then has no official cameras. Use `demo/backup_render.labelled.mp4` for step 3.

### 1 · Upload a shaky raw fan clip

- **Click:** fan window → **Clip nou** → Festival: **Beach, Please!** → drag `fan_01.mp4` onto the page
  (**Trage un video oriunde pe ecran**) → **GLOW it**.
- **The jury sees:** the upload bar (**Se încarcă · N%**), then **Intră în nucleu…** and the dive into the planet.
- **If it fails** (an error under the button, **Încearcă din nou**, or nothing happens for 15 s): skip to step 3 with
  `demo/backup_render.labelled.mp4`.

### 2 · GLOW dispatches SYNC → SENT → POW → HOOK, live

- **Click:** nothing. Talk over it.
- **The jury sees:** the agents' rows **SYNC**, **SENT**, **POW**, **HOOK**, **RANDARE**, each with its one-line result.
  On the synthetic clip: SYNC finds Yeat, «Talk», the build-up; SENT finds 2 screams and the sung chorus; POW makes
  a 16.6 s edit, 86% the fan's own picture; HOOK opens with the scream at the drop.
- **If it fails:** the studio shows the **simulat** badge (the backend is unreachable), or **GLOW nu a putut termina
  clipul**, or nothing moves for 30 s. Say the backup sentence and play `demo/backup_render.labelled.mp4`.

### 3 · Before / after, side by side

- **Click:** **Sari la rezultat →** once **RANDARE** is done. Play **Înainte** and **După GLOW**.
- **The jury sees:** the raw shaky clip next to the 18.2 s edit. The edit opens with the scream at the second drop and
  the caption „POV: ai țipat când a venit drop-ul la Yeat”. Then come the build-up, the drone shot at the first drop,
  the stage camera over the moment a head blocks the fan's view, the slow-motion scream, and the crowd camera at the
  second drop. The sound is the fan's own all the way.
- **Backup:** `demo/backup_render.labelled.mp4`: the same edit, made by the same chain.

### 4 · CHOIR: one clip from all the phones at the same chorus

- **Click:** the CHOIR clip in the app (`/studio/choir`) plays the placeholder, marked **simulat**: CHOIR does not run
  in the backend yet (BE-24). Its result screen says "214 telefoane": that is placeholder text. Show the backup instead.
- **The jury sees:** `demo/backup_choir.labelled.mp4`: the chorus of «Talk», cut on the beat across **6 phones**,
  over one phone's continuous sound, with a caption. Which phone gives the sound depends on the footage (it can win a
  tie with another phone), and the caption follows the moment. Read both from the backup, not from this page:

  ```bash
  python3 -c 'import json; e = json.load(open("demo/backups.json"))["backups"]["choir"]; print(e["duration_s"], "s"); print(*e["lines"], sep="\n")'
  ```

  It prints the clip's length, then the agents' lines. The phone is at the end of the `CHOIR:` line (`… sound from
  fan_02`), the caption is in quotes in the `HOOK:` line.

### 4b · CREW: friends filming the same moment (not in CLAUDE.md §10)

- **Click:** the app cannot start a crew edit yet. **Crew** → **Crew nou** makes a crew and an invite code, but
  there is no button for the edit (it runs through the API, BE-13). So this step is always shown from its backup.
- **The jury sees:** `demo/backup_crew.labelled.mp4`: 21.2 s from two friends' phones (fan_01 and fan_02), 15 cuts
  on the beat, over fan_01's own sound.

### 5 · ECHO: which edit styles perform (simulated)

- **Click:** staff window → **Ce funcționează**. **Sursa datelor** is already on **Date simulate**.
- **The jury sees:** median views and shares per kind of edit, and **Cu GLOW vs fără GLOW**. Every chart has the
  **SIMULAT** badge. Say "date simulate".
- **If it fails** (the backend is down, so the panel cannot load): show `demo/backup_echo.png`, the screenshot from
  "Before the show". It shows simulated data, so say so.

### 6 · A backup exists for every step

The table above. `python3 scripts/make_backups.py --check` says they are all there and unchanged.

## How to show a backup

- **Today:** play the **labelled copy** full screen in the laptop's video player (Mac:
  `open demo/backup_render.labelled.mp4`; Linux: `xdg-open demo/backup_render.labelled.mp4`). The red badge
  "ÎNREGISTRARE DE REZERVĂ · filmări simulate" stays in the top left corner for the whole clip. Before you press play,
  still say the backup sentence from [the honesty rule](#the-honesty-rule-read-this-first).
- Never play `demo/backup_<x>.mp4` without `.labelled` on stage. That is the checked file, and it has no badge.
- **When FE-23 is merged:** the app plays the backup by itself when a run fails or the backend cannot be reached, and
  shows **"înregistrare de rezervă"** on it. Still say the sentence.

## Where the copies live

The backups are not in git: `demo/*.mp4` (with the labelled copies), `demo/backups.json`, `demo/replay/` and
`demo/*.png` are git-ignored. Keep two copies:

- **The demo laptop:** `demo/` in the repo folder, made there with the command above.
- **The server:** `demo/` in the repo folder on the server. Which folder that is: **to confirm with Antonio**
  (docs/deploy.md does not say). Copy the laptop's files there after the ECHO screenshot (step 4 of "Before the
  show"). `--delete` removes replay files left over from an older backup:

  ```bash
  rsync -av demo/backup_*.mp4 demo/backups.json <server>:<repo folder>/demo/
  rsync -av --delete demo/replay/ <server>:<repo folder>/demo/replay/
  rsync -av demo/backup_echo.png <server>:<repo folder>/demo/          # once the screenshot exists
  ```

  Then, on the server: `python3 scripts/make_backups.py --check`.
  Or make them on the server itself: generate the synthetic footage there (docs/deploy.md §3), then run the same
  command. That is 2–3 minutes on a 16-core laptop; a smaller server takes longer.

## Make the backups again

```bash
docker compose run --rm -e GLOW_GIT_COMMIT=$(git describe --always --dirty) glow python scripts/make_backups.py [options]
```

- **When:** after any change to the agents, the renderer or the footage, and before the show, on the demo laptop
  (its timings are the ones the replay plays). Commit first.
- **What it does:** runs the solo edit (fan_01), CHOIR (fan_01 … fan_06, the chorus) and CREW (fan_01 + fan_02),
  each into `runs/backups/<time>/<step>/`. It copies a run into `demo/` only if **every** `glow.verify` check passed.
  Then it makes the labelled copy (same frames, the sound copied unchanged, both checked). The video, the labelled
  copy, the replay folder and the manifest entry go in together: if any of them fails, the older backup is put back.
- **Options:**
  - `--only solo choir crew`: make only some of them.
  - `--footage real`: use the real footage, once it is unpacked into `footage/` (docs/onboarding.md, step 4) and its
    `footage/metadata.json` no longer says SIMULATED. Without it, the script refuses in one sentence. With real
    footage the badge says only "ÎNREGISTRARE DE REZERVĂ".
  - `--solo CLIP`, `--crew CLIP CLIP …`, `--choir CLIP CLIP …`, `--section chorus`: other clips (the real footage
    may name its files differently).
- **Exit codes:**
  - **0:** every backup was written.
  - **1:** at least one step failed a check or crashed. That step wrote nothing (`REFUSED` says why) and its older
    backup is kept. The others were written. In the rare case that putting the older backup back also failed, the
    line says `FAILED … demo/ may now hold parts of two … backups`. Fix what it names, then run it again.
  - **2:** the footage asked for is not there, or `demo/backups.json` cannot be read. Nothing ran.
- **`GLOW_GIT_COMMIT=$(git describe --always --dirty)`** puts the commit in the manifest, with `-dirty` when the code
  had uncommitted changes (`git_dirty: true`). The container has no git. Without the variable, the script reads the
  commit from `.git/` in a normal clone, but it cannot tell whether the tree is clean, so `--check` warns.
- **Older commands:** `python -m glow.run … --backup` and `scripts/sent_demo_edl.py --backup` are refused (exit 2,
  nothing runs) and print the `make_backups.py --only solo` command. They used to copy a clip over
  `demo/backup_render.mp4` without the manifest, the labelled copy or the replay. If that file is replaced by hand,
  `--check` says `backup_render.mp4 was replaced after make_backups ran`.

## Check the backups: `--check` and `demo/backups.json`

`python3 scripts/make_backups.py --check` reads the manifest and, for every backup:

- compares the video and the labelled copy with their size and SHA-256 (`PROBLEM … was replaced after make_backups ran`
  or `… is missing`);
- compares the replay folder with its SHA-256 (`PROBLEM … was changed after make_backups ran`);
- warns if the backup was made from uncommitted code, from another commit than this checkout, or with no way to
  tell (`WARNING …`).

It exits 1 on any `PROBLEM`, 0 otherwise. The manifest has one entry per step (`solo`, `choir`, `crew`), each with:

| Field | Meaning |
| --- | --- |
| `demo_step`, `demo_step_title` | the step in this runbook: `1-3`, `4`, `4b` |
| `file`, `bytes`, `sha256`, `duration_s` | the checked video in `demo/` (glow.verify ran on it) |
| `labelled` | the copy to show on stage: `file`, `bytes`, `sha256`, and the `badge` text burned into it |
| `label` | always "înregistrare de rezervă" |
| `simulated` | `true` if made from the synthetic footage (`footage/metadata.json` says SIMULATED) |
| `made_at` | when it was copied into `demo/` (UTC, ISO 8601) |
| `git_commit`, `git_dirty` | the code it was made with; `git_dirty`: `true` = uncommitted changes, `null` = not known |
| `plan` | `rules`, or `llm` once the planning step (BE-23) is merged and has a key |
| `footage` | the clips, the reference recording, the official cameras the edit used and `metadata.json`, each with path, size and SHA-256; CHOIR also has the part of the song |
| `verify` | every `glow.verify` check with its detail (all pass, or there would be no backup) |
| `replay` | the folder with the run's JSON for the studio (below), its file list and SHA-256 |
| `lines`, `seconds` | the agents' one-line results (CHOIR's soundtrack phone and caption, step 4) and the seconds per step |
| `total_s` | how long the run took, start to finish: the last event's `at_s`, so replaying `events.json` at `at_s` takes as long |
| `machine` | what it ran on: `cpu`, `cores`, `ram_gb` (in Docker: the VM's), `os`, `docker`, and the load average (1, 5, 15 min) before and after the run (`load_before`, `load_after`) |
| `run_dir` | the full run in `runs/` on the machine that made it |

## For FE-23: the replay format

`demo/replay/<step>/` (`solo`, `choir`, `crew`) holds the files a live run serves at `/api/runs/<id>/files/<name>`,
with the same names and content: `sync.json`, `sent.json`, `hook.json`, `edit.edl.json`, `glow.json`. So the studio
can replay a backup with the converters `web/src/shared/backend.ts` already has. FE-23 has some work to do first:

- export `toSyncInfo`, `toSentData`, `toHookInfo` and `toUiEdl` (today they are private to `backend.ts`);
- take `onEvent` out of `useGlowRun`'s closure, or give it a file base, so it reads `<base>/<name>` instead of
  `runFile(id, name)`.

The files:

- `events.json`: the run's progress events in order, in the shape the SSE stream sends them, each with `at_s`, the
  seconds since the run started.
  - The first is the event, as a live run's first step: `{"step": "event", "state": "done", "line": "Beach, Please!
    2026 (test mini-event) (simulat)"}` (from `footage/metadata.json`).
  - Then the agents' `{"state": "started" | "done", "step", "line"}`.
  - The last one is the API's `{"state": "finished", "ok": true, "problems": [], "failed_checks": [], "seconds": {…}}`.
  - Fed to `onEvent` at their `at_s` (or faster), they replay the run as it happened.
  - The `at_s` are the real timings of the machine in the entry's `machine`, never rescaled. On an overloaded VM one
    solo run took 398 s instead of 42–55 s: such a backup is re-made on the demo laptop, not sped up in the file.
- Also there: `verify.json` and `contact_sheet.jpg` (glow.verify's result), and the agent's own result: `pow.json`
  (solo), `crew.json` or `choir.json`. `planner.json` appears once BE-23 is merged.
- CREW and CHOIR: `clips/NN_<phone>/sync.json` and `sent.json` for every phone. The top-level `sync.json` and
  `sent.json` are the soundtrack phone's (`crew.json` / `choir.json` → `soundtrack`), so all three steps load the
  same way.
- The video: `backups.json` → `<step>` → `labelled.file` for the stage (it has the badge), `file` for the checked
  copy. How the app reaches `demo/` (a copy in `web/public/`, a Vite alias or an API route) is FE-23's choice.
- Why not the placeholder format (`/media/<clip>.sent.json` + `useClipData` + `simulatedInput`)? `simulatedInput`
  takes only SENT and the EDL. It fills SYNC from the demo set list (confidence 0.94) and calls every HOOK a
  `scream_drop`. A backup would then show values GLOW did not find. The live run's files keep the real SYNC and HOOK
  results.
- `tests/test_make_backups.py::test_replay_has_what_the_studio_reads` checks that a real run's files still have
  every field these converters read.

## Timings measured so far

On a 16-core Linux laptop, synthetic footage, 13 Dec 2026: two runs each (the 55 s solo run started with an
empty reference cache). Each run includes the render (8–19 s) and `glow.verify` (14–15 s).

| Step | Seconds |
| --- | --- |
| solo (fan_01, 24 s clip → 18.2 s edit) | 42–55 |
| CHOIR (6 phones → 7.2 s) | 55–57 |
| CREW (2 phones → 21.2 s) | 46–49 |
| `make_backups.py`, all three, with the labelled copies | 132 |

Real timings on the real footage, on the laptop and the server, come with BE-29 (`docs/timings.md`).
