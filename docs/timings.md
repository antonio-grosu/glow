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

### Synthetic footage (simulated)

*Filled in below after the run.*

### Real footage

*To measure* (phase 2): Steze's footage, on a quiet laptop.

## 5. Server

### Real footage

*To measure* (phase 2): the same footage, on `glow.grosu-development.com`, with no fan edits running.

## 6. Phase 2: what is still needed

1. **The real footage** in one folder on the laptop and on the server, with its event's `metadata.json`: the reference recording, set times, camera roles.
2. **A quiet laptop.** On 2026-12-13 other agents were running heavy tests on it, so the synthetic numbers above are flagged busy where they were.
3. **A server run**, with no fan edits in its worker.
4. **This page:** each machine's table, and any clip over 2 minutes named with its slowest step. Then BE-29's "done when" is met.
