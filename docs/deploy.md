# Deploying GLOW on the server

For whoever runs `https://glow.grosu-development.com`. Run every command in the repo folder on the server. This page
covers only what is in the repo: the reverse proxy, HTTPS and where the folder lives are the server's own setup.

## 1. Update to the latest main

```bash
git pull
docker compose build      # needed only when requirements.txt or the Dockerfile changed; harmless otherwise
docker compose up -d      # restarts the API with the new code
```

- The database migrations (`glow/migrations/NNN_*.sql`) run when the API starts. Nothing else to run.
- `docker-compose.yml` mounts the repo folder into the container, so `git pull` alone changes the code.
  `docker compose up -d` recreates the container only when the image or the compose settings changed. For code-only
  changes, the API's `--reload` (in `docker-compose.yml`) restarts it on changes under `glow/`, and the restart runs the
  migrations. When in doubt: `docker compose restart glow`.

## 2. The environment for tonight (12 Dec)

`docker-compose.yml` on main passes three demo switches into the container: `GLOW_STATS_SIMULATED`,
`GLOW_TIKTOK_DEMO` and `GLOW_DEMO_NO_REFERENCE`. All three default to `1`. A variable that is only exported in the server's shell does **not** reach the
API. Put them all in a `docker-compose.override.yml` next to `docker-compose.yml`. Compose reads that file automatically
and adds its `environment` to the service's. It is a server file: don't commit it.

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

Then `docker compose up -d` again. `docker compose config` shows the environment the container will get.

`GLOW_DEMO_NO_REFERENCE=1` is a labelled DEMO fallback (`glow/festivals.py`). When the festival has no event with a
ready reference recording, the upload is accepted instead of `409 no_reference`. The clip is kept with
`"reference": "demo_none"` and no event, and its first step in the app says "DEMO: no official recording yet, the edit
uses your footage only". SYNC then finds nothing, so the edit uses the fan's own sound and picture, with no official
cameras. When an event's reference is ready, uploads use it as before. Set it to `"0"` to get `409 no_reference` back.

`ANTHROPIC_API_KEY` turns on GLOW's LLM planning step (`glow/planner.py`). `docker-compose.yml` takes it from the
git-ignored `.env` file next to it (one line, `ANTHROPIC_API_KEY=…`, `chmod 600`) or from the shell that runs
`docker compose`. Never commit it; `docker compose config` prints it, so don't run that where others can see. Without
it every edit is planned by the rules and the run report says "plan: reguli". To check that it reaches the container
(this prints only `True` or `False`):
`docker compose run --rm glow python -c "import os; print(bool(os.environ.get('ANTHROPIC_API_KEY')))"`.

`GLOW_PLAN_TIMEOUT_S` (optional, seconds) is how long the planning step may take per clip, every try included; empty or
not a positive number means the default, 20 s. When it runs out, the edit is planned by the rules ("plan: reguli (no
answer in time)"). Raise it on a machine where Claude's answer takes longer, e.g. `GLOW_PLAN_TIMEOUT_S=30` in the same
env file. The tests ignore both variables.

## 3. Optional: the synthetic test footage

The server has no footage: `/health` says `footage: 0 fan clips, 0 official cameras`. Until the test event has its
reference recording (`footage/official/stage_cam.mp4`), uploads work only through `GLOW_DEMO_NO_REFERENCE` (section 2),
without official cameras; with it off they answer `409 no_reference`. The footage is
gitignored, so `git pull` never brings it. To make it on the server:

```bash
cd web && npm install && npm run media && cd ..          # about 2-3 min; on the host, not in Docker
docker compose run --rm glow python scripts/use_synthetic_footage.py
```

- `npm run media` runs `web/tools/footage/make_media.py` with the host's `python3`. It needs ffmpeg, numpy, scipy and
  Playwright with its chromium (`pip install playwright` then `python3 -m playwright install chromium`). It renders
  the synthetic concert into `web/public/media/`.
- `use_synthetic_footage.py` copies those clips into `footage/fans/` and `footage/official/` and rewrites
  `footage/metadata.json` and `footage/ground_truth.json`.
- Then `curl -s https://glow.grosu-development.com/api/festivals` should show `"reference": "ready"` for
  `beachplease-2026-n4-main`.

Instead of generating it, a teammate who already has the `footage/` videos can copy them into `footage/fans/` and
`footage/official/` on the server.

## 4. Check it

```bash
scripts/smoke_test.sh https://glow.grosu-development.com
```

It needs bash, curl and python3 only. It runs from any machine, not only the server. It checks `/health` and lists
every check that is not OK. It checks `/api/festivals` and says whether an event has a ready reference. It then signs
up a throwaway fan account (`smoke+<time>@example.com`, a random password that is never printed) and uploads a
4-second test pattern with a 440 Hz tone. It follows that run until it is `finished` or `failed` (2 minutes at most),
then checks `/api/me`, `/api/me/stats` and `/api/me/perks`. Every step prints `PASS` or `FAIL` with the HTTP code and
the error's `code` and `detail`. The script exits 1 if any step failed. Each run leaves one account and one clip on the
server.

What failures mean:

- `upload 409 no_reference`: there is no reference recording yet and `GLOW_DEMO_NO_REFERENCE` is off. See section 3,
  or switch it on (section 2). `docker compose config` shows whether the container gets it.
- `me/perks 404 not_found`: the server runs code older than the perks (BE-09). See section 1.
- `run finished … ok: False` with `failed check: sound in place` is still a `PASS`. The whole chain ran and rendered;
  GLOW's own render check fails on a test pattern with a pure tone. This is what a local run gives.
