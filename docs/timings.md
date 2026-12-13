# Timings: the whole chain against the 2-minute target

BE-29 (US-25). How long GLOW takes on one fan clip, step by step, on the demo laptop and on the server.

Status (2026-12-13), **phase 1**:

- **Done:** the script (`scripts/timings.py`) and its tests. The laptop's numbers on the **synthetic footage (simulated)**, below.
- **Not done:** the **real footage** is still with Steze. The laptop's real numbers and every server number say *to measure*.
- **Not met yet:** BE-29's "done when" needs real numbers from both machines. It cannot be met before the footage arrives (phase 2).

## 1. The target

CLAUDE.md §7: **one 30–60 s fan clip processed in under 2 minutes**. The 2 minutes cover what GLOW does after the upload:

- every agent (SYNC → SENT → POW → HOOK);
- the EDL;
- the render;
- the `glow.verify` checks.

That is the time from the upload ending to the before/after being ready. The script times exactly that:
`glow.orchestrator.run`, with the render, as on stage.

It does not count:

- the upload itself;
- waiting in the worker's queue behind other clips;
- the browser loading the result.

## 2. What the script measures

For every clip it runs the whole chain **twice per run**:

| run | reference cache | stands for |
| --- | --- | --- |
| **cold** | empty | the first clip of an event: SYNC's fingerprint of the whole reference, the decoded reference sound and the music map are computed and stored |
| **warm** | filled by the cold run | every later clip of the event: all of that is read back (`glow/refcache.py`) |

- **The shared cache is never touched.** The cold run's cache is a new folder inside the output folder. It is removed after each clip. `runs/cache/ref` is never read, written or deleted, so nobody else's cache is affected.
- **Before a cold run** the script also clears what the process remembers: the reference's sha256 and ffprobe's answers. This is how a freshly started server begins.
- **Warm-up.** Before the table, the first clip runs once untimed. It loads librosa's compiled code, which every process pays for once. That run's time is printed as "first clip after the process started". `--no-warmup` puts it back in the table.

Per run it keeps:

- **every step's seconds** (`report["seconds"]` from the orchestrator): `constant_fps`, `sync`, `sent`, `pow`, `hook`, `render`, `verify`;
- **the wall time** around the whole call: what the fan waits. `other` = wall time minus the steps. That is the EDL writing and validation, which have no step of their own in the report;
- the CPU seconds;
- the clip's length and the edit's length (ffprobe);
- whether every `glow.verify` check passed;
- the reference cache's hits and misses;
- **the load average before and after**.

**CREW** (the first 4 clips, a group of friends) and **CHOIR** (all clips, the chorus) are timed the same way, as separate rows. A flow that is not possible on the footage gets an ERROR row that says why.

**Busy machine.** Other work on the machine slows every step down. A run is flagged **busy** when the 1-minute load average was:

- above a quarter of the cores before it (4 on a 16-core laptop), or
- above twice that after it (the run itself adds a few).

A busy number is never this machine's normal speed. Measure again when it is quiet.

**The verdict.** PASS means every run of the row, cold and warm, finished within 120 s. The **slowest step** is the step with the most seconds in the cold run (the worst case). The table cells are medians over `--runs`.

The script writes the files below into `runs/timings/<time>/` (or `--out`):

- `timings.json`: every number of every run, and the machine (CPU, cores, RAM, OS, Docker, git commit, a hash of `glow/`);
- `timings.md`: the table it prints;
- every run's folder, renders included, to watch.

## 3. How to run it

Close other heavy work first, and check with `uptime` that the 1-minute load average is low (below 4 on 16 cores).

**On the demo laptop**, from the repo folder:

```bash
docker compose run --rm -e GLOW_GIT_COMMIT="$(git describe --always --dirty --abbrev=12)" glow \
  python scripts/timings.py footage/fans --label "demo laptop" --runs 3
```

- The Docker image has no git. `GLOW_GIT_COMMIT` passes the commit in, with `-dirty` if files changed. Without it, the script reads the commit from `.git`, or says "unknown" in a git worktree.
- Real footage: pass its folder (any `.mp4`/`.mov`; names do not matter) and the event's metadata, for example `python scripts/timings.py footage/real --metadata footage/real/metadata.json`. The footage label ("synthetic (simulated)" or "real") comes from the metadata's `SIMULATED` note. `--footage "real (Steze, 2026-12-…)"` overrides it.
- Faster checks: `--runs 1`, `--flows single` (no CREW / CHOIR rows), or a few clips by name.

**On the server**, in the repo folder there (`docs/deploy.md`), with the same footage copied into the same folder:

```bash
docker compose run --rm -e GLOW_GIT_COMMIT="$(git describe --always --dirty --abbrev=12)" glow \
  python scripts/timings.py footage/fans --label "server" --runs 3
```

The API's editing worker shares the server's CPU. Run the script when no fan edits are running, or the rows come out busy.

Copy the printed table into the machine's section below, with the date, and say whether a row was busy.

## 4. Demo laptop

### Synthetic footage (simulated), 2026-12-13, **busy machine**

The 6 synthetic phones (10–24 s each), CREW on fan_01–fan_04, and CHOIR on all 6 at the chorus, run once each, cold and warm.

**The laptop was busy.** Other agents were running full test suites, and the 1-minute load average was **12–23 on 16 cores** during these runs. Every row is flagged busy, so these are **not** the laptop's normal speed. A wait of 30 minutes for a load below 4 did not succeed.

**demo laptop**: Intel(R) Core(TM) Ultra 9 285H, 16 cores, 30.8 GB RAM, Debian GNU/Linux 13 (trixie) (Linux-7.0.0-44-generic-x86_64-with-glibc2.41), in Docker, commit 787a1a35213e (code ca07212ab445272e). Footage: synthetic (simulated). 1 run(s) per clip, medians; load average (1, 5, 15 min) [19.21, 15.85, 13.43] before, [20.47, 16.97, 14.58] after.

First clip after the process started (warm-up, not in the table): 24.6 s.

| clip | length | edit | cold total | warm total | constant_fps | sync | sent | pow | hook | render | verify | crew | choir | other | slowest step | ≤ 120 s | load |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| fan_01 | 24.0 | 18.2 | 23.7 | 25.7 | 0.1 / 0.0 | 1.9 / 1.4 | 1.2 / 1.0 | 2.1 / 2.1 | 0.0 / 0.0 | 9.4 / 11.5 | 8.9 / 9.8 | – / – | – / – | 0.0 / 0.0 | render (9.4 s) | PASS | 14.4–17.1 busy |
| fan_02 | 20.0 | 15.6 | 19.0 | 18.5 | 0.1 / 0.0 | 2.4 / 2.0 | 1.1 / 0.9 | 2.0 / 1.7 | 0.0 / 0.0 | 8.1 / 8.9 | 5.4 / 4.9 | – / – | – / – | 0.0 / 0.0 | render (8.1 s) | PASS | 12.0–14.7 busy |
| fan_03 | 10.4 | 10.4 | 14.0 | 12.4 | 0.1 / 0.0 | 2.6 / 2.0 | 0.9 / 0.5 | 1.5 / 1.0 | 0.0 / 0.0 | 5.9 / 5.5 | 3.1 / 3.4 | – / – | – / – | 0.0 / 0.0 | render (5.9 s) | PASS | 12.8–14.7 busy |
| fan_04 | 10.4 | 11.6 | 14.2 | 26.7 | 0.1 / 0.0 | 2.3 / 1.8 | 1.0 / 0.6 | 1.5 / 0.9 | 0.0 / 0.0 | 6.3 / 18.7 | 3.1 / 4.8 | – / – | – / – | 0.0 / 0.0 | render (6.3 s) | PASS | 12.2–23.4 busy |
| fan_05 | 10.4 | 11.6 | 13.2 | 12.7 | 0.1 / 0.0 | 1.9 / 1.9 | 0.8 / 0.6 | 1.6 / 0.9 | 0.0 / 0.0 | 6.0 / 6.2 | 2.9 / 3.1 | – / – | – / – | 0.0 / 0.0 | render (6.0 s) | PASS | 20.0–23.4 busy |
| fan_06 | 10.4 | 11.6 | 14.1 | 13.1 | 0.1 / 0.0 | 2.4 / 2.1 | 0.8 / 0.6 | 1.4 / 0.9 | 0.0 / 0.0 | 6.2 / 6.2 | 3.2 / 3.2 | – / – | – / – | 0.0 / 0.0 | render (6.2 s) | PASS | 18.1–20.0 busy |
| CREW (4 clips, total length) | 64.8 | 21.2 | 37.4 | 35.0 | 0.3 / 0.0 | 8.1 / 7.5 | 3.4 / 3.0 | – / – | 0.0 / 0.0 | 11.7 / 11.7 | 9.5 / 8.8 | 4.5 / 3.9 | – / – | 0.0 / 0.0 | render (11.7 s) | PASS | 16.1–18.1 busy |
| CHOIR (6 clips, total length) | 85.6 | 7.2 | 35.4 | 36.8 | 0.5 / 0.0 | 10.4 / 11.3 | 4.5 / 4.3 | – / – | 0.0 / 0.0 | 5.0 / 5.5 | 9.0 / 10.5 | – / – | 5.9 / 5.2 | 0.0 / 0.0 | sync (10.4 s) | PASS | 16.6–20.5 busy |

Seconds; step cells are cold / warm (empty / filled reference cache). Totals are wall time around the whole run, as the fan waits; other = wall time minus the steps (EDL writing and validation). PASS: every run of the row within 120 s. busy: the 1-minute load average was above 4 before a run or above 8 after it, so that row is slower than this machine's normal speed.
Over 2 minutes: none.

What the numbers say:

- **Every row is far under 2 minutes**, even on the busy laptop:
  - solo edits: 13–27 s per 10–24 s clip;
  - CREW (4 phones): 35–37 s;
  - CHOIR (6 phones): 35–37 s.
  This is CLAUDE.md §7's ballpark (14–24 s per 10–24 s clip on a quiet laptop).
- **The slowest step is the render** (6–12 s) on every solo clip and on CREW. The `glow.verify` checks come second (3–10 s). For CHOIR it is SYNC: 6 phones, one after the other.
- **Cold vs warm makes little difference here.** The synthetic reference is only 26 s long, so the cache saves about 1 s per clip (`seconds_saved` in `timings.json`). The load noise is larger than that, for example fan_04's warm render (18.7 s). With a real 1-hour reference, the cold run also computes SYNC's fingerprint of the whole recording, about 14 s more (CLAUDE.md §5).
- **The output is the same.** Cold and warm runs gave identical EDLs for all 8 rows, and every `glow.verify` check passed in every run.
- **The numbers add up.** In `timings.json`, the steps add up to the wall time within 0.02 s (each step is rounded to 0.01 s).
- **CREW's report has no cache counts:** `run_crew` does not count the reference cache.
- **Load matters a lot.** The chain uses about 5 CPU seconds per wall second (ffmpeg and numpy run on many cores). In a second attempt with 3 runs per clip, the load average rose to 16–23. fan_01 then took **41–58 s** and fan_02 35–36 s. That run was stopped before it finished, so it has no table (its progress log only, in `runs/timings/laptop-synthetic-3runs/`).

### Real footage

*To measure* (phase 2): Steze's footage, on a quiet laptop.

## 5. Server

### Real footage

*To measure* (phase 2): the same footage, on `glow.grosu-development.com`, with no fan edits running.

## 6. Phase 2: what is still needed

1. **The real footage** in one folder on the laptop and on the server, with its event's `metadata.json`: the reference recording, set times, camera roles.
2. **A quiet laptop** (1-minute load average below 4), and `--runs 3`. On 2026-12-13 other agents were running heavy tests on it, so every synthetic number above is flagged busy.
3. **A server run**, with no fan edits in its worker.
4. **This page:** each machine's table, and any clip over 2 minutes named with its slowest step. Then BE-29's "done when" is met.
