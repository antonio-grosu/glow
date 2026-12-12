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

`docker-compose.yml` on main passes only two GLOW variables into the container: `GLOW_STATS_SIMULATED` and
`GLOW_TIKTOK_DEMO`. Both default to `1`. A variable that is only exported in the server's shell does **not** reach the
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
      # GLOW_DEMO_NO_REFERENCE: "1"                          # only once task A is merged to main: read its README section first
```

Then `docker compose up -d` again. `docker compose config` shows the environment the container will get.

If task A changes `docker-compose.yml` to pass these variables itself, follow its README section instead.

## 3. Optional: the synthetic test footage

The server has no footage: `/health` says `footage: 0 fan clips, 0 official cameras`, and every upload answers
`409 no_reference` until the test event has its reference recording (`footage/official/stage_cam.mp4`). The footage is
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

- `upload 409 no_reference`: there is no reference recording yet. See section 3, or switch on
  `GLOW_DEMO_NO_REFERENCE` once task A is merged.
- `me/perks 404 not_found`: the server runs code older than the perks (BE-09). See section 1.
- `run finished … ok: False` with `failed check: sound in place` is still a `PASS`. The whole chain ran and rendered;
  GLOW's own render check fails on a test pattern with a pure tone. This is what a local run gives.
