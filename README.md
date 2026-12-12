# GLOW

Turns every fan video from Beach, Please! and NIBIRU into a clip that looks edited by the festival, keeping the fan's
real emotion. Project context: [CLAUDE.md](CLAUDE.md). Web app: [web/README.md](web/README.md).

**New on the project? Start with [docs/onboarding.md](docs/onboarding.md)**: setup, which branch to start from, how the
backend fits together, rules of the repo. Trying a model in SENT: [docs/sent-yamnet.md](docs/sent-yamnet.md).

## Backend: start here (Linux and Mac)

Everything Python runs inside Docker, so every laptop and the server use exactly the same Python, ffmpeg and fonts.
You only install Docker.

1. **Install Docker.** Mac: [Docker Desktop](https://www.docker.com/products/docker-desktop/) (pick "Apple chip" on
   M1/M2/M3/M4 Macs) and open it once so it runs. Linux: Docker Engine + the compose plugin.
2. **Build the image** (from this folder; the first time takes a few minutes):
   ```bash
   docker compose build
   ```
   Build again only when `requirements.txt` or `Dockerfile` change. Code changes need no rebuild.
3. **Check that everything is in place:**
   ```bash
   docker compose run --rm glow python -m glow.doctor
   ```
   Every line should say `OK`. `footage` says `WARN` until step 4.
4. **Get the test footage** (the video files are not in git):
   - Linux, with the synthetic concert already generated in `web/public/media`
     (`cd web && npm run media` makes it):
     ```bash
     docker compose run --rm glow python scripts/use_synthetic_footage.py
     ```
   - Mac: ask a teammate for the `footage/` videos and copy them into `footage/fans/` and `footage/official/`.
     `footage/metadata.json` and `footage/ground_truth.json` are already in git.
5. **Run the tests** (about 4 minutes; the first run also builds the test cases):
   ```bash
   docker compose run --rm glow pytest            # everything except the slow tests
   docker compose run --rm glow pytest -m slow    # SYNC on a 1-hour reference, every phone end to end, a 2-minute clip (~2.5 min)
   ```
6. **Render the demo edit and check it:**
   ```bash
   docker compose run --rm glow python -m glow.render demo/fan_01.edl.json
   docker compose run --rm glow python -m glow.verify demo/fan_01.edl.json runs/<folder it printed>/final.mp4
   ```
   The clip, `contact_sheet.jpg` (a frame from every cut) and the reports land in `runs/` on your laptop.
7. **SYNC: find where a fan clip sits in the concert:**
   ```bash
   docker compose run --rm glow python -m glow.agents.sync footage/fans/fan_03.mp4
   docker compose run --rm glow python scripts/sync_demo_edl.py   # the demo edit with SYNC's offset, rendered and checked
   ```
   `sync.png` shows how it decided.
8. **SENT: find the emotion and plan the mix:**
   ```bash
   docker compose run --rm glow python -m glow.agents.sent footage/fans/fan_01.mp4
   docker compose run --rm glow python -m glow.agents.sent --eval          # score against the ground truth
   docker compose run --rm glow python scripts/sent_demo_edl.py            # SYNC -> SENT -> render -> checks
   ```
   The tests that measure the voice need the clean voice of the test footage once:
   `docker compose run --rm glow python scripts/sent_ground_truth.py`.
9. **POW, HOOK + the whole edit, automatic:** one command from the raw fan clip to the checked final clip:
   ```bash
   docker compose run --rm glow python -m glow.run footage/fans/fan_01.mp4   # SYNC -> SENT -> POW -> HOOK -> render -> checks
   docker compose run --rm glow python -m glow.agents.pow footage/fans/fan_01.mp4   # only the cuts (no render)
   docker compose run --rm glow python -m glow.agents.hook footage/fans/fan_01.mp4  # only the hook + caption (no render)
   docker compose run --rm glow python -m glow.look footage/fans/fan_01.mp4         # is the fan's picture usable?
   docker compose run --rm glow python -m glow.music footage/official/stage_cam.mp4 # beats and drops
   ```
   `pow.png` shows why POW cut where it did; `final.mp4` and `contact_sheet.jpg` are the result.
   `--backup` copies the clip to `demo/backup_render.mp4` if every check passed (watch it first).
10. **Start the API:** `docker compose up`, then open http://127.0.0.1:8000/health. Stop it with Ctrl+C.
    At startup it creates the database `runs/glow.sqlite3` and applies the migrations in `glow/migrations/` that are
    missing. By hand: `docker compose run --rm glow python -m glow.db migrate`.

### Accounts

Fans sign up and sign in with an email and a password (`POST /api/auth/signup`, `/api/auth/login`, `/api/auth/logout`,
`GET /api/me`; contract in `docs/planning/user-stories-plan.md`, BE-02). Staff accounts cannot be made by signing up;
the team makes them with `glow.users`:

```bash
docker compose run --rm glow python -m glow.users add-staff --email ana@example.com --name "Ana"   # asks for the password twice
docker compose run --rm -T glow python -m glow.users add-staff --email ana@example.com             # no terminal: prints a random one, once
docker compose run --rm glow python -m glow.users list                                             # emails are shown masked
docker compose run --rm glow python -m glow.users set-password --email ana@example.com            # also signs the account out everywhere
```

- The session is the `glow_session` cookie (HttpOnly, SameSite=Lax, 30 days). On the server, behind HTTPS, set
  `GLOW_HTTPS=1` so the cookie is also `Secure` (browsers then send it over HTTPS only; leave it unset on the laptop).
- Logins are limited to 5 failures per email and 20 per IP in 15 minutes. The IP is the one uvicorn sees: behind a
  reverse proxy start uvicorn with `--proxy-headers --forwarded-allow-ips=<the proxy's IP>`, or every fan shares the
  proxy's IP (and its limit). GLOW does not read `X-Forwarded-For` itself.
- Passwords are stored only as scrypt hashes, session tokens only as SHA-256; logs show emails masked (`a•••@gmail.com`).

### Good to know

- `docker compose run --rm glow <command>` runs one command in a fresh container and removes it afterwards.
  The repo folder is shared with the container, so it reads your files and writes results next to them.
- Linux: if `id -u` is not 1000, run `export UID; export GID=$(id -g)` first, so the files the container writes
  belong to you.
- The database file is `runs/glow.sqlite3` (not in git). The `GLOW_DB` environment variable puts it elsewhere, e.g.
  `docker compose run --rm -e GLOW_DB=runs/try.sqlite3 glow python -m glow.db migrate`; the tests use a temporary file.
- Is the EDL right? `docker compose run --rm glow python -m glow.edl check <edl.json>` lists every problem in plain words.
