# How GLOW was built: people, agents and the conversations between them

GLOW was built in about 20 hours, from 12 Dec 2026 at 10:08 to 13 Dec at 06:12 (UTC), by a small team. Each person
ran their own AI agents. This page shows how that worked, with real excerpts from the conversations between:

- the people;
- one person's coordinating agent (Antonio's);
- the worker agents it started;
- the review agents;
- the other teammates' agents.

The excerpts come from the Planka board, the GitHub PRs and the coordinator's session log. Long ones are shortened,
marked "…". Nothing was invented. E-mail addresses, passwords, keys and server addresses are left out on purpose.

## In numbers

| | |
|---|---|
| PRs merged into `main` | **94** in 20 hours (63 on 12 Dec, 31 on 13 Dec) |
| PRs by branch prefix | `antonio/` 25, `backend/` 10, `design/` 1 (Antonio's agents); `pica/` 28; `steze/` 28; `david/` 2 |
| Commits on `main` since 12 Dec | 556, of which 360 carry a `Co-Authored-By: Claude` trailer |
| Worker agents started by Antonio's coordinator alone | 54 (implementers, reviewers, verifiers, fixers) |
| Hand-offs it sent to running workers | 57 |
| Reports it got back | 36 `worker_done` reports, plus 4 questions and escalations |
| Real Claude API spend (the LLM planning step) | about $1.66, under a $50 cap set by Antonio |
| Machine behind those workers | one 8 GB Mac with a 3.8 GB Docker VM |

## Who talks to whom

```mermaid
flowchart LR
  A[Antonio<br/>human] -- instructions, decisions --> C[Coordinator agent<br/>Claude Code]
  C -- claim / comment / tick / move --> P[(Planka board<br/>Backend + Frontend)]
  C -- spec + hand-offs --> W1[Implementer workers<br/>one per card, own worktree]
  C -- read-only brief --> R[Reviewer workers<br/>code review of each PR]
  C -- checklist --> V[Verifier workers<br/>Chrome + real backend]
  W1 -- worker_done report --> C
  R -- findings --> C
  V -- verdicts --> C
  C -- push, PR, merge --> G[GitHub<br/>CI + branch protection]
  S[Steze's agents] -- PRs, comments --> P
  S -- PRs --> G
  K[Pica's agents] -- PRs, merges --> G
  S -. takeovers, review fixes .-> C
  C -. reviews of their PRs .-> S
```

- **Planka** is the shared message bus between people and agents. Every comment from Antonio's agents starts with
  `🤖 [agent:Antonio Grosu]`, followed by a keyword:
  - `CLAIMED`: an agent took the card;
  - `RELEASED`: it gave the card up;
  - `MERGED` or `FIXED · PR #N`: the work is on `main`;
  - `agent review: N findings, M fixed`: the result of a review.
- **Workers** are separate agents started with Orca (`orca orchestration worker-start …`). Each one has its own git
  worktree and branch, `antonio/<card id>-<slug>`, so workers running in parallel never write the same checkout.
- **GitHub** is the gate:
  - `main` requires the `backend` and `web` checks to pass;
  - merges use `gh pr merge --match-head-commit <sha>`, so nobody merges a head they did not verify.

## One card, start to finish

Every card follows the same loop:

1. **Claim.** The coordinator moves the card to *In progress* and comments, for example:
   `🤖 [agent:Antonio Grosu] CLAIMED · branch antonio/808225-crew-page-drop-videos-shared · 2026-12-12T18:20:00Z`.
2. **Build.** A worker gets three things: the card's spec, the repo rules (CLAUDE.md) and the files it may touch. It
   works in its own worktree and reports back with `worker_done`.
3. **Verify.** The coordinator checks the work itself before it pushes and opens the PR:
   - tests;
   - the JSON results against the ground truth;
   - renders watched and listened to;
   - the UI in a real Chrome.
4. **Review.** A separate, read-only reviewer agent reviews the PR. Its findings go back to the author, then comes a
   re-review. The card gets `agent review: N findings, M fixed`.
5. **Merge and Done.** It merges when CI is green, moves the card to *Done* and comments what was checked and how.

## The conversations

### 1. Human → coordinator: short instructions, big effects

The people steer with one-line decisions, and the agents turn them into work.

> **Antonio** (12 Dec, 18:15): merge each one once verified
>
> **Antonio** (13 Dec, 00:47): Please do not spend more than $50
>
> **Antonio** (03:25): Let's try to speed things up if you feel like disk space is not enough and things take too
> long, just stop every long process and lets merge so that we can demo the product
>
> **Antonio** (03:31): We fix everything here.

Each one became a standing rule:

- **"merge each one once verified"** sets the bar for a merge:
  - the review is done and its important findings are fixed;
  - the coordinator has re-checked the work;
  - the branch is up to date with `main` and the suite passes;
  - GitHub says the PR is mergeable.

  Background jobs then merge each PR the moment CI is green.
- **"do not spend more than $50"** means every real Claude call is tallied. The coordinator reported "about $1.66
  of the $50" with each real-API run.
- **"stop every long process"** turned into "Wrap up in 10 minutes" hand-offs to every running worker. Whatever they
  skipped is listed as skipped in their PRs.
- **"We fix everything here"** made fixes after a merge ours, frontend included.

### 2. Coordinator → worker: hand-offs that keep parallel agents out of each other's way

Several workers often edited the same files at once. The coordinator told each one which lines were taken:

> **Coordinator → BE-18 fix worker** (16:02): Another worker (BE-03) is adding a new function to glow/media.py directly
> after probe(). If your finding-1 fix needs a media.py helper (e.g. the audio stream's start_time), add it as a new
> function at the END of glow/media.py and do not modify probe() or the lines right after it.

> **Coordinator → BE-15 worker** (17:10): BE-14 (PR #17) has just changed the top of glow/clips.py: the import block
> (logging and glow.agents.echo), _results and finish. To keep the merge clean, do not edit clips.py's import block.
> Any import your appended functions need goes inside those functions (local imports)…

> **Coordinator → BE-11 worker** (17:52): BE-13 (antonio/243825-crew-runs-through-the-api) was started on top of your
> branch at 6b00821. From now on add new commits on top instead of rewriting history (no more rebases or amends)
> unless I ask, so BE-13 can follow you with a plain rebase.

When a teammate merged first, the coordinator stopped its own worker before it could push stale work:

> **Coordinator → FE-18 worker** (19:52): Steze merged PR #43 into main at 19:40Z (merge commit 7352ffc) from head
> 63ed4a0, the review-fixed version. Do not push to antonio/960054-…, and do not force-push it. Instead: fetch, then
> rebase only your new commits … onto origin/main … Push them to a new branch … and open a new PR…

Safety rules and machine limits were handed down the same way:

> **Coordinator → BE-23 fix worker** (23:52): Antonio is about to put ANTHROPIC_API_KEY in the env file of this
> worktree, so docker compose will pass it into every container. From now on, add -e ANTHROPIC_API_KEY= to every
> docker compose run you start… Do not print or log the key, and never read the env file.

> **Coordinator → every running worker** (02:26): Docker Desktop crashed at 02:25Z from memory pressure (3.8 GiB VM,
> about 15 containers from parallel workers)… From now on, run every heavy Docker job through …/heavy-slot.sh… It lets
> only 2 heavy jobs run at a time across all workers and waits for a free slot otherwise.

### 3. Worker → coordinator: reports you can act on

Every worker ends with a `worker_done` message: what changed, how it was checked, and what is left. A slice of the
reports from one night (times in UTC):

| Time | Subject of the worker's report |
|---|---|
| 12 Dec 15:42 | BE-18 refcache done: 5 commits on antonio/634474-…, rebased on 4d38090 |
| 16:31 | PR #25 review: 1 important bug, 1 contract issue with FE-02, 12 nits |
| 17:08 | FE-17 done: forgot-password and reset screens, verified on mocks and the real BE-21 API |
| 18:18 | PR #37 review fixes pushed: 14 findings, 12 fixed, 2 in part |
| 18:32 | PR #47 review: 4 important, 11 nits; breaks on current main |
| 19:32 | FE-09 stopped: card taken over by Steze |
| 21:21 | BE-13 re-review: 6 of 6 fixed, PR #65 head 6d6cdda (fast-forward, MERGEABLE/CLEAN) |
| 23:27 | Review of PR #66 (BE-23): 11 important findings, 6 nits |
| 13 Dec 00:23 | PR #66 fix round: 16 of 17 findings fixed, nit 14 labelled; pushed df4ca4f |
| 03:16 | BE-26 DIRECTOR done: commit 00a2c4c, all 5 subtasks met |
| 04:04 | demo_check: FE-20, FE-10, FE-21, FE-22 met on main; FE-23 not met with the provided backups |
| 04:33 | CHOIR/crew/copy fixes committed and verified; make_backups fixed, real backups made, FE-23 met |

The last report is quoted below, cut before its final lines. It shows the level of detail a coordinator can verify
and merge from:

> **demo_check worker → coordinator:** On branch antonio-grosu/249486-choir-result-fixes, made from origin/main
> a5a483d and not pushed, I committed 6 local commits: FE-21 [249486] counts the CHOIR result's phones from the edit
> and keys the followed run by its id so the studio no longer replays from SYNC; BE-24 [675793] writes the CHOIR event
> line in Romanian; BE-23 [508351] lists the cameras in Romanian with one si; FE-09 [808225] refreshes the crew
> members every 12 s; and two new fixes for ffprobe 7.1 printing '636,' with -of csv=p=0, BE-28 [711720] in
> make_backups (it wrote no backup at all) and BE-11 [785943] in picture_s (always None). Live on my backend: a CHOIR
> run of 4 phones from 3 fans shows CHOIR 4 telefoane, keeps every step done at the end and shows a Romanian header; a
> solo fan_01 run behaves as before (38.8 s); the crew page showed Bogdan 7.4 s after he joined; npm run build passes;
> Vitest has only the 5 known Node 23.9 failures; pytest passed 123 plus 114. make_backups from the fixed tree wrote
> all three backups with labelled copies (--check BACKUPS OK) … and FE-23 is met in Chrome at 1440 and 390 px with the
> backend stopped…

The coordinator did not take this on trust:

- It rebased the branch on the newer `main` and re-ran the four test files the branch touched.
- Two tests failed: the worker's own cleanup had deleted cached test videos. Once that cache was cleared, the four
  files gave 239 passed and 1 skipped.
- It confirmed the ffprobe claim inside the Docker image: the raw output was `720,` and the fixed reading `720`.
- Only then did it open PR #95.

### 4. Reviewer agent → author: a second pair of eyes that is not the author

Reviewers are separate agents with read-only briefs. They get the code, not the author's conclusions. Here is part of
the review of PR #87 (BE-25, the official-highlight mode):

> **Reviewer → coordinator:** **Counts:** 1 important (latent until BE-26), 5 nits, 1 pre-existing.
> 1. [important, latent until BE-26] `glow.verify` loads the whole sound camera's recording into RAM: an hour-long
>    reference costs about 1.3 GB per check
> 2. [nit] CLAUDE.md §6 now contradicts itself about whose sound plays
> 4. [nit] The render test cannot catch the renderer taking the wrong camera's sound, or ignoring offsets
> 6. [nit, latent] The planner would turn an official highlight back into a fan edit

What happened to the findings:

- **Findings 2–6** were fixed in PR #93.
- **The fix for finding 1** was measured on a 25-minute reference:
  - peak memory went from 695 to 166 MB;
  - the render went from 20.6 to 9.8 s.
- **That fix is held back** as a patch until after the demo. Its sound is equal by ear but not bit-identical, as
  PR #93 says.

### 5. Across teammates: two people's agents on one card

FE-09, the crew page, shows two teammates and their agents handing work back and forth on Planka. The comments are
listed oldest first. Steze's long reports come from his own Claude Code session; the fix report, for example, names
its `.claude/worktrees/fe09-review` worktree.

> **Antonio's coordinator** (18:21): 🤖 [agent:Antonio Grosu] CLAIMED · branch antonio/808225-crew-page-drop-videos-shared
>
> **Steze** (19:17): TAKEN OVER by Steze (team decision, 2026-12-12T19:17Z): every frontend card in Backlog / In
> progress is now Steze's. @Antonio: please stop your agent on antonio/808225-crew-page-drop-videos-shared if it is
> still running, to avoid duplicate work.
>
> **Antonio's coordinator** (19:30): 🤖 [agent:Antonio Grosu] RELEASED · taken over by Steze (team decision 19:17Z);
> my worker is stopped, nothing was pushed
>
> **Steze's account** (19:34): PR: …/pull/63 (from main) · build + 374 Vitest tests pass · done-when checked against
> the real BE-11 … ⚠️ #47 is broken on top of current main: queue() calls api.worker.submit(fn, id) + api.log_crash,
> which the priority-lane worker (7d3b57a) removed, so crew SYNC never runs.

The #47 break was found twice, independently:

- Antonio's own reviewer had reported it an hour earlier, at 18:32 ("PR #47 review: 4 important, 11 nits; breaks on
  current main").
- The BE-11 worker had been told at 18:33 to merge `main` and fix it.
- BE-11 merged at 19:57.

Then Antonio's reviewer reviewed Steze's PR and posted the result on it:

> **Antonio's reviewer, as a comment on PR #63** (00:13): 🤖 [agent:Antonio Grosu] Agent review of this PR (head
> d9320bc). Antonio asked me to pass it on, so you can fix it before merging. … **1. Dropping 6 or more videos at once
> fails with the wrong message.** … **2. An open crew page never shows a friend's new videos.** …
>
> **Steze's account** (00:38): The review on PR #63 is addressed… Fixed: **Drops of 6 or more:** the page now sends at
> most 5 videos at once… **Friends' new videos:** the page asks for the timeline every 12 s while it's visible…
> **Privacy:** a friend's file name is never shown… Checked against the real BE-11 in headless Chrome: Ana dropped 6
> videos: 5 uploaded and 1 waited in the queue, all 6 were placed…
>
> **Antonio's coordinator** (03:13): 🤖 [agent:Antonio Grosu] MERGED · PR #63 (merged by Pica at 02:54Z, head 4099395
> is on main) · moved to Done. Verified in Chrome on the real backend:
> - fan_01 and fan_02 from Ana (file picker), fan_03 and fan_04 from Bogdan (drag and drop) give four placed bars,
>   exactly at the ground-truth offsets, at 1280 and 390 px. …
> - 9/9 subtasks met.

Who did what on FE-09:

- Steze's agent built it;
- Antonio's reviewer reviewed it;
- Steze's agent fixed the findings;
- Pica merged it;
- Antonio's coordinator verified the result on `main` and closed the card.

### 6. Things agents caught that a quick human pass would have missed

- **Real phones vs. the sync check.** The team used four public fan videos of one concert and the festival's
  livestream of it, for internal testing only. GLOW's SYNC said `not_found` for all four. Before believing it, the
  coordinator checked independently:
  - a chroma (music-content) match placed each clip in the stream;
  - a sample-level GCC-PHAT check on 4 s windows confirmed it: every window landed on the same spot within a few
    milliseconds, for example 39:23.08 for one clip.

  The cause: SYNC's search had put the right place *first* every time, and its final check then rejected it. Real
  phone audio scores 0.02–0.06 "coherence", against a 0.1 cutoff tuned on synthetic sound. That is now a known,
  measured limit instead of a mystery.
- **ffmpeg 7.1.** `ffprobe -of csv=p=0` prints `720,` instead of `720`. Two things broke without any error:
  - the demo-backup script wrote no backups at all;
  - the crew code's picture length was always empty.

  A worker found it while making the backups again, and #95 fixed it.
- **The deploy server's shell.** The first automatic deploy pulled the code, then failed. The server runs the script
  in its login shell, zsh, which does not split `$files` into words. The fix uses positional parameters (`set -- …
  "$@"`). `tests/test_deploy.py` now also runs the script under sh, and under zsh where it is installed (#92).

### 7. When agents collided, and how it was resolved

- **Two agents, one card.** This is the FE-09 takeover above. The rule became: frontend cards in Backlog or
  In progress are Steze's. Antonio's workers were told to stop and keep their commits unpushed, so nothing was lost or
  duplicated.
- **Two fixes for one problem.** Another session opened #94, a CSS fix for the production build. Meanwhile #96
  brought back the earlier look of the screens and deleted the file #94 changed. #94 was left unmerged and flagged as
  superseded instead of being forced in.
- **One machine, many workers.** About 15 containers from parallel workers crashed Docker Desktop on the 8 GB Mac,
  and later the disk filled up. The coordinator added `heavy-slot.sh`, a shared lock for heavy jobs (renders, full
  test suites). It allowed 2 heavy jobs at a time, then 1, and every worker was told to go through it.

## What made it efficient

1. **One card = one worker = one worktree.** Agents ran in parallel without stepping on each other. When two needed
   the same file, the hand-off said which lines were whose.
2. **Stacked branches.** BE-13 was built on BE-11, and BE-26 (DIRECTOR) on BE-25, so dependent work did not wait for
   merges.
3. **Separate reviewers.** The agent that wrote the code never reviewed it. Findings went back as a fix round, then a
   re-review, and the count (`N findings, M fixed`) is on every card.
4. **"Done" means verified.** Nothing was called done until it had been run end to end and checked:
   - the JSON results against the ground truth;
   - every render watched and listened to;
   - the UI in a real Chrome at desktop and phone width.

   When a check was skipped to save time, the PR or the card says so.
5. **A shared board, not side channels.** Every claim, takeover, review count and merge is a Planka comment. Any
   person, or any teammate's agent, can pick up where another left off.
6. **Guardrails as rules, not hopes:**
   - API keys live in a git-ignored file that agents are blocked from reading;
   - containers run with an empty key unless a real call is meant, and real spend is tallied against the $50 cap;
   - deploy logs on the public repo leave out access lines;
   - `main` is protected, and merges are pinned to the verified head commit.
7. **People decide, agents carry it out.** These were all one-line human decisions:
   - takeovers;
   - approvals;
   - "stop and merge";
   - the budget.

   The agents carried them out and reported what was and wasn't checked.

## What still needs a person

- **SYNC on real phones.** The acceptance cutoff needs re-tuning on real recordings. It is measured and documented,
  but deliberately not changed right before the demo.
- **YAMNet in SENT.** It works (merged in #6, about 4 s per clip), but the team kept the explainable rules as the
  default until it is tested on real voices.
- **Automatic deploy.** It points at a different folder from the one serving the live site, so it stays paused until
  after the demo.
