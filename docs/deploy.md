# Deploying GLOW on the server

For whoever runs `https://glow.grosu-development.com`. This page covers only what is in the repo: the reverse proxy,
HTTPS and where the folder lives are the server's own setup. `/srv/glow` below stands for the repo folder on the
server, wherever it is.

- To deploy: GitHub → **Actions** → **Deploy** → **Run workflow** (section 4). By hand on the server:
  `scripts/deploy.sh main https://glow.grosu-development.com`.
- To go back: the failed deploy's log ends with the exact command (section 5).
- First time: section 6 (the deploy user, its key, the secrets), then the first deploy.

## 1. The production setup

The server runs `docker-compose.prod.yml` on top of `docker-compose.yml`. Laptops keep the development setup (plain
`docker compose`, with `--reload` and the repo mounted live).

```bash
docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.override.yml up -d --build
```

- **The code is in the image.** The Dockerfile copies `glow/` (with the migrations), `scripts/` and `data/` (terms,
  perks, common passwords). Nothing of the repo folder is mounted, so the server runs exactly the commit it built.
  A code change needs a rebuild: `scripts/deploy.sh` builds on every deploy. Docker's layer cache keeps it cheap:
  a code-only change rebuilds only the three `COPY` layers (about 1 s on a laptop, measured), and only a
  `requirements.txt` change reinstalls the libraries.
- **Mounted:** `runs/` (the database `runs/glow.sqlite3`, uploads and renders, references, caches; kept across
  deploys) and `footage/`, read-only (`footage/metadata.json` is the test event, a tracked file that `git checkout`
  updates; the test videos are not in git, section 3).
- **No `--reload`**, one uvicorn process (the editing worker runs inside it, `glow/worker.py`), and
  `restart: unless-stopped`: the API comes back after a crash or a reboot.
- **Its own image name**, `glow-backend-prod`, so it never replaces the development image `glow-backend`.
- The container runs as user `1000:1000` (`docker-compose.yml`): `runs/` must stay writable by that user.
- **Needs Docker Compose 2.24.4 or newer** (`docker compose version`): `docker-compose.prod.yml` uses `!override`
  to replace the development mount instead of adding to it.
- With `-f`, compose no longer reads `docker-compose.override.yml` by itself: name it, as above. `scripts/deploy.sh`
  adds it when it exists.

`docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.override.yml config` shows what
the container will get. `docker inspect <container>` shows its mounts (only `runs` and `footage`) and its command
(no `--reload`).

## 2. The environment switches

`docker-compose.yml` on main passes three demo switches into the container: `GLOW_STATS_SIMULATED`,
`GLOW_TIKTOK_DEMO` and `GLOW_DEMO_NO_REFERENCE`. All three default to `1`. A variable that is only exported in the
server's shell does **not** reach the API. Put them all in a `docker-compose.override.yml` next to
`docker-compose.yml`. It is a server file: don't commit it. Git ignores untracked files, so deploys leave it alone.

```yaml
services:
  glow:
    environment:
      GLOW_HTTPS: "1"                                        # the session cookie is Secure (HTTPS only)
      GLOW_PUBLIC_URL: https://glow.grosu-development.com    # the address in password-reset links
      GLOW_STATS_SIMULATED: "1"                              # post stats are simulated, labelled "simulat" in the app
      GLOW_TIKTOK_DEMO: "1"                                  # TikTok connect is the labelled DEMO stand-in, no real OAuth
      GLOW_DEMO_NO_REFERENCE: "1"                            # uploads work without a reference recording (DEMO, below)
```

Then deploy again (section 4), or run the command of section 1.

`GLOW_DEMO_NO_REFERENCE=1` is a labelled DEMO fallback (`glow/festivals.py`). When the festival has no event with a
ready reference recording, the upload is accepted instead of `409 no_reference`. The clip is kept with
`"reference": "demo_none"` and no event, and its first step in the app says "DEMO: no official recording yet, the edit
uses your footage only". SYNC then finds nothing, so the edit uses the fan's own sound and picture, with no official
cameras. When an event's reference is ready, uploads use it as before. Set it to `"0"` to get `409 no_reference` back.
The smoke test's upload needs either this switch or a ready reference.

`ANTHROPIC_API_KEY` turns on GLOW's LLM planning step (`glow/planner.py`). `docker-compose.yml` takes it from the
git-ignored `.env` file next to it (one line, `ANTHROPIC_API_KEY=…`, `chmod 600`) or from the shell that runs
`docker compose`. Never commit it; `docker compose config` prints it, so don't run that where others can see. Without
it every edit is planned by the rules and the run report says "plan: reguli". To check that it reaches the container
(this prints only `True` or `False`):
`docker compose run --rm glow python -c "import os; print(bool(os.environ.get('ANTHROPIC_API_KEY')))"`.

`GLOW_PLAN_TIMEOUT_S` (optional, seconds) is how long the planning step may take per clip, every try included; empty or
not a positive number means the default, 30 s. When it runs out, the edit is planned by the rules ("plan: reguli (no
answer in time)"). Raise it on a machine where Claude's answer takes longer, e.g. `GLOW_PLAN_TIMEOUT_S=45` in the same
env file. The tests ignore both variables.

## 3. Optional: the synthetic test footage

The server has no footage: `/health` says `footage: 0 fan clips, 0 official cameras`. Until the test event has its
reference recording (`footage/official/stage_cam.mp4`), uploads work only through `GLOW_DEMO_NO_REFERENCE` (section 2),
without official cameras; with it off they answer `409 no_reference`. The footage is
gitignored, so a deploy never brings it. To make it on the server:

```bash
cd web && npm install && npm run media && cd ..          # about 2-3 min; on the host, not in Docker
docker compose run --rm glow python scripts/use_synthetic_footage.py
```

- `npm run media` runs `web/tools/footage/make_media.py` with the host's `python3`. It needs ffmpeg, numpy, scipy and
  Playwright with its chromium (`pip install playwright` then `python3 -m playwright install chromium`). It renders
  the synthetic concert into `web/public/media/`.
- `use_synthetic_footage.py` copies those clips into `footage/fans/` and `footage/official/` and rewrites
  `footage/metadata.json` and `footage/ground_truth.json`. Plain `docker compose run` is the development setup, which
  can write `footage/` (the production container mounts it read-only).
- If that rewrite changes the two tracked JSON files, the next deploy refuses to start (section 4: changes to tracked
  files). Undo it with `git checkout -- footage/` once the videos are in place: the tracked files describe the same
  synthetic event.
- Then `curl -s https://glow.grosu-development.com/api/festivals` should show `"reference": "ready"` for
  `beachplease-2026-n4-main`.

Instead of generating it, a teammate who already has the `footage/` videos can copy them into `footage/fans/` and
`footage/official/` on the server.

## 4. Deploy from GitHub

GitHub → **Actions** → **Deploy** → **Run workflow** (with "Use workflow from" on `main`), choose the ref (`main` by
default, or a commit or tag on `main`), **Run workflow**. Nothing deploys by itself: merges to `main` do not deploy
(Q22).

**Only reviewed code is deployed.** The ref must be a commit merged into `main`; any other branch is refused. That is
by design: a key that deploys any branch equals push access plus root on the server (the deploy user is in the
`docker` group). The team can widen it later, knowing that. The workflow only runs from `main` (`if:`), and its
secrets live in the `production` Environment, which only `main` may use (section 6).

The workflow (`.github/workflows/deploy.yml`) connects to the server over SSH with the deploy key and sends the ref.
On the server, the key may run one thing only, `scripts/deploy_ssh.sh`, which runs `scripts/deploy.sh <ref>
https://glow.grosu-development.com`. Its output is the workflow's log, and the run's summary repeats the main lines.

`scripts/deploy.sh` does, in order:

1. **One deploy at a time.** It takes a lock (`flock` on `.git/glow-deploy.lock`). A second deploy, from GitHub or by
   hand, waits for the first one to end (at most 15 minutes, `GLOW_DEPLOY_LOCK_WAIT_S`). On GitHub, the `deploy`
   concurrency group also queues a second run instead of cancelling the running one. GitHub keeps only one waiting run:
   a third click replaces the one that waits.
2. **Notes the current commit**: `current commit: <sha> <subject>`.
3. **Refuses changes to tracked files** (it lists them). Untracked files, such as `docker-compose.override.yml`, are
   fine.
4. **`git fetch`**, then checks out the ref as a detached HEAD: `main`, or a commit or tag on `main`. An unknown ref,
   a commit that is not on `main` (`git merge-base --is-ancestor`), and a commit older than the production setup (no
   `docker-compose.prod.yml`, section 5) are refused before anything changes.
5. **Builds the image**, every time (section 1), and says how long it took.
6. **`up -d`**: the container is recreated on the new image.
7. **Waits for `/health`** to answer `200` (at most 3 minutes, `GLOW_DEPLOY_HEALTH_TIMEOUT_S`). If it never does, the
   log shows the container's status and its last log lines (without the access lines, whose paths can hold crew invite
   codes).
8. **Runs the smoke test** against the live address (section 7).

Steps 1 to 4 refuse with exit code 3 and change nothing. After the checkout, any failure ends the log like this (from
a local test with a deliberately broken commit):

```
FAIL  festivals  500  internal_error something went wrong on the GLOW server
...
SOME STEPS FAILED

01:30:48  DEPLOY FAILED at step 'smoke test': a step above says FAIL
01:30:48  Checked out now: 0ae389e test: commit C1, /api/festivals broken. Before this deploy the server ran: 8bfc970 …
To go back to the previous commit, run on the server:

    cd /srv/glow && git checkout --detach 8bfc9708ddbc9fc6643dc282c9983c89d4558db4 && docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.override.yml up -d --build

then check it: /srv/glow/scripts/smoke_test.sh https://glow.grosu-development.com
```

The server keeps the failed commit running until someone goes back (section 5): there is no automatic rollback.

By hand on the server, the same deploy, with the installed copy (section 6):
`sudo -u glow-deploy -H env GLOW_DEPLOY_REPO=/srv/glow /usr/local/lib/glow/deploy.sh main https://glow.grosu-development.com`.
The server stays on a detached HEAD at the deployed commit, so update it this way, not with `git pull`.

If a deploy is cancelled half-way (the workflow's 30-minute timeout, a lost connection), the server may have the new
commit checked out with the old container still running. Deploy again, or go back.

## 5. Go back to the previous commit

Copy the command at the end of the failed deploy's log, and run it on the server as the deploy user:

```bash
cd /srv/glow && git checkout --detach <previous commit> \
  && docker compose -f docker-compose.yml -f docker-compose.prod.yml -f docker-compose.override.yml up -d --build
scripts/smoke_test.sh https://glow.grosu-development.com
```

A successful deploy also prints this command for the commit it replaced (`to go back later: …`).

Or, from GitHub: run **Deploy** with the previous commit as the ref (it is on `main`). That also runs the smoke test.

**Commits older than the production setup** (before BE-31, no `docker-compose.prod.yml`) can only be gone back to by
hand: the button and `deploy.sh` refuse them, with nothing changed. The failed deploy's log then says so and prints
the hand procedure, which goes back to the development setup those commits ran (the repo folder mounted, `--reload`):

```bash
sudo -u glow-deploy -H bash -c 'cd /srv/glow && git checkout --detach <previous commit> && docker compose up -d --build'
scripts/smoke_test.sh https://glow.grosu-development.com
```

Plain `docker compose` reads `docker-compose.yml` and the server's `docker-compose.override.yml`, as before BE-31.
To come back to production afterwards, deploy `main` again (the installed scripts do not depend on the checkout).

## 6. One-time setup on the server (Q22)

The key that GitHub holds may only update the GLOW folder and restart its container. It belongs to a deploy user whose
SSH key is tied to one command.

1. **The tools.** The server needs `git`, Docker Compose 2.24.4 or newer, `flock` (util-linux), `curl` and `python3`
   (the smoke test). `ffmpeg` is optional: without it the smoke test uploads `scripts/smoke_clip.mp4`.
2. **The deploy user**, with no password login, in the `docker` group, owning the repo folder:

   ```bash
   sudo adduser --disabled-password --gecos "GLOW deploy" glow-deploy
   sudo usermod -aG docker glow-deploy
   sudo chown -R glow-deploy:glow-deploy /srv/glow
   sudo chown -R 1000:1000 /srv/glow/runs        # the container writes runs/ as 1000:1000 (section 1)
   ```

   Membership in `docker` lets a user control every container on the host. What keeps this account to GLOW is that it
   has no password and its only key runs one command (step 4). Teammates who run git in the folder do it as that user
   (`sudo -u glow-deploy git -C /srv/glow log -1`); otherwise git refuses a folder owned by someone else.
3. **Read access to the repo.** The repo is private, so the deploy user needs its own read-only key for GitHub:

   ```bash
   sudo -u glow-deploy ssh-keygen -t ed25519 -N "" -C "glow server, read-only" -f /home/glow-deploy/.ssh/github_glow
   ```

   Add `/home/glow-deploy/.ssh/github_glow.pub` in GitHub → the repo's **Settings** → **Deploy keys**, without write
   access. Then, as `glow-deploy`, add to `~/.ssh/config`:

   ```
   Host github.com
       IdentityFile ~/.ssh/github_glow
       IdentitiesOnly yes
   ```

   and switch the folder's remote: `git -C /srv/glow remote set-url origin git@github.com:antonio-grosu/glow.git`.
   Check it: `sudo -u glow-deploy git -C /srv/glow fetch`.
4. **The key GitHub Actions uses** to reach the server. Make it on your own machine, not on the server:

   ```bash
   ssh-keygen -t ed25519 -N "" -C "github actions deploy" -f glow_actions_deploy
   ```

   **Install the forced command and the deploy logic outside the repo, owned by root**, so that no checkout can
   change what the key runs. Copy them from the reviewed `main`, not from the working folder:

   ```bash
   sudo -u glow-deploy git -C /srv/glow fetch
   sudo install -d -o root -g root -m 755 /usr/local/lib/glow
   sudo -u glow-deploy git -C /srv/glow show origin/main:scripts/deploy_ssh.sh | sudo tee /usr/local/lib/glow/deploy_ssh.sh >/dev/null
   sudo -u glow-deploy git -C /srv/glow show origin/main:scripts/deploy.sh | sudo tee /usr/local/lib/glow/deploy.sh >/dev/null
   sudo chown root:root /usr/local/lib/glow/*.sh && sudo chmod 755 /usr/local/lib/glow/*.sh
   ```

   `glow-deploy` cannot write there. **Re-install them the same way, by hand and deliberately, whenever a reviewed PR
   changes `scripts/deploy.sh` or `scripts/deploy_ssh.sh`**: deploys never update them.

   Put the public half in `/home/glow-deploy/.ssh/authorized_keys` on the server, on one line, with the forced
   command and `restrict`:

   ```
   restrict,command="GLOW_DEPLOY_REPO=/srv/glow /usr/local/lib/glow/deploy_ssh.sh https://glow.grosu-development.com" ssh-ed25519 AAAA… github actions deploy
   ```

   `restrict` turns off forwarding and the terminal. `command=` runs the installed `deploy_ssh.sh` whatever is asked:
   it takes the ref the workflow sends, checks it, and runs the installed `deploy.sh` next to it, on the folder
   `GLOW_DEPLOY_REPO`, with the address above. `deploy.sh` deploys only commits on `main` (section 4). Anything else
   is refused.
5. **The `production` Environment and its secrets.** GitHub → the repo's **Settings** → **Environments** → **New
   environment** `production`. Protect it: **Deployment branches and tags** → **Selected branches and tags** → add
   `main` only (optionally also **Required reviewers**). Then add the secrets **to that Environment** (its **Environment
   secrets**), not as repository secrets, and delete any repository secret named `DEPLOY_*`: a run started from another
   branch, with an edited copy of the workflow, then never gets them.

   | Secret | Value |
   | --- | --- |
   | `DEPLOY_SSH_KEY` | the private half, the whole file `glow_actions_deploy`. Then delete your local copy. |
   | `DEPLOY_HOST` | the server's address, e.g. `glow.grosu-development.com` |
   | `DEPLOY_USER` | `glow-deploy` |
   | `DEPLOY_KNOWN_HOSTS` | the server's host keys: the output of `ssh-keyscan -t ed25519 <host>`, checked against `ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub` on the server |
   | `DEPLOY_PORT` | optional, only when SSH is not on port 22 |

   The workflow writes the key to a file only the job can read, never prints it, deletes it at the end, and accepts
   only the host keys in `DEPLOY_KNOWN_HOSTS` (`StrictHostKeyChecking=yes`).
6. **Move the server to the production setup**, once, by hand as the deploy user, after this setup is on `main` and
   the scripts are installed (step 4):

   ```bash
   sudo -u glow-deploy -H env GLOW_DEPLOY_REPO=/srv/glow /usr/local/lib/glow/deploy.sh main https://glow.grosu-development.com
   ```

   It builds `glow-backend-prod`, replaces the development container and runs the smoke test. The database in
   `runs/` is kept. If the folder had changes to tracked files, `git checkout` stops: see section 4, step 3. If
   `up -d` says port 8000 is already allocated, the old container was started under another compose project name:
   `docker ps` shows it; `docker stop <its name>`, then run the command above again.
7. **The first run from the button**: Actions → Deploy → Run workflow → `main`. It should end with `ALL PASSED` and
   `DEPLOYED <commit>`.

## 7. Check it: the smoke test

```bash
scripts/smoke_test.sh https://glow.grosu-development.com
```

It needs bash, curl and python3 only. It runs from any machine, not only the server. It checks `/health` and lists
every check that is not OK. It checks `/api/festivals` and says whether an event has a ready reference. It then signs
up a throwaway fan account (`smoke+<time>@smoke.glow.test`, a random password that is never printed) and uploads a
4-second test pattern with a 440 Hz tone. It follows that run until it is `finished` or `failed` (2 minutes at most),
then checks `/api/me`, `/api/me/stats` and `/api/me/perks`. Every step prints `PASS` or `FAIL` with the HTTP code and
the error's `code` and `detail`. The script exits 1 if any step failed.

Each run leaves one account and one clip on the server, as **test data**. An address on `smoke.glow.test` (`.test` is
reserved for tests, so no real fan has one) is a test account (`glow/users.py`), and so is `smoke+…@example.com`, the
smoke test's address before. A test account's clips:

- are never assigned to staff and never appear in a staff queue, count or review; an old smoke clip already in a queue
  leaves it at the next share-out (API start-up, or any finished edit);
- never unlock perks;
- never get ECHO's edit features, so they are never ECHO data;
- never count in the staff comparison "Cu GLOW vs fără GLOW".

What failures mean:

- `upload 409 no_reference`: there is no reference recording yet and `GLOW_DEMO_NO_REFERENCE` is off. See section 3,
  or switch it on (section 2).
- `me/perks 404 not_found`: the server runs code older than the perks (BE-09). Deploy `main`.
- `run finished … ok: False` with `failed check: sound in place` is still a `PASS`. The whole chain ran and rendered;
  GLOW's own render check fails on a test pattern with a pure tone. This is what a local run gives.

## 8. How this was tested

Everything except the real server and GitHub's runner was run locally (BE-31, 13 Dec):

- a bare repo stood for GitHub and a clone for the server, with the production setup on port 8031 and the repo folder
  not mounted;
- deploys from one commit to the next passed the smoke test; a code-only commit rebuilt in 1 s and the container
  served the new code;
- a commit that breaks `/api/festivals` failed at the smoke test, and the printed go-back command restored the
  previous commit, which passed the smoke test again;
- a commit that crashes at start-up failed at the `/health` wait, with the container's traceback in the log;
- two deploys at once: the second waited for the first; with no wait allowed, it was refused; changes to a tracked
  file and an unknown ref were refused without changing anything;
- `scripts/deploy_ssh.sh` refused `main; touch /tmp/pwned` and deployed `main`;
- after the smoke tests, no smoke clip was in the staff queue (`GET /api/staff/clips`), even with every clip forced
  to `ok`; the smoke account unlocked no perks and its clips got no ECHO features, while a real fan's clip next to them
  was assigned, got its features and unlocked its perks;
- `actionlint` reports no problem in `.github/workflows/deploy.yml`.

Not tested yet: the workflow on GitHub and SSH to the real server (they wait for the deploy key, section 6).

## 9. Demo backups

The stage demo has a checked backup of every step in `demo/` (`scripts/make_backups.py`). How to make them, check them
and copy them to this server: `docs/demo-runbook.md`.
