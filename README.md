# GLOW

[![backend](https://github.com/antonio-grosu/glow/actions/workflows/backend.yml/badge.svg?branch=main)](https://github.com/antonio-grosu/glow/actions/workflows/backend.yml)

Turns every fan video from Beach, Please! and NIBIRU into a clip that looks edited by the festival, keeping the fan's
real emotion. Project context: [CLAUDE.md](CLAUDE.md). Web app: [web/README.md](web/README.md).

**New on the project? Start with [docs/onboarding.md](docs/onboarding.md)**: setup, which branch to start from, how the
backend fits together, rules of the repo. Trying a model in SENT: [docs/sent-yamnet.md](docs/sent-yamnet.md).

## Backend: start here (Linux and Mac)

Deploying or updating the server, and checking it with `scripts/smoke_test.sh`: [`docs/deploy.md`](docs/deploy.md).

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
5. **Run the tests** (about 16 minutes with the footage; the first run also builds the test cases):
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
   The stage backups (every demo step, checked, with a manifest) come from `scripts/make_backups.py`
   (`docs/demo-runbook.md`). `--backup` only copies this clip over `demo/backup_render.mp4` without updating
   `demo/backups.json`, so `make_backups.py --check` will flag it.
10. **Start the API:** `docker compose up`, then open http://127.0.0.1:8000/health. Stop it with Ctrl+C.
    At startup it creates the database `runs/glow.sqlite3` and applies the migrations in `glow/migrations/` that are
    missing. By hand: `docker compose run --rm glow python -m glow.db migrate`.

### CI

Every pull request and every push to `main` runs [`.github/workflows/backend.yml`](.github/workflows/backend.yml), the
`backend` check (the badge above shows it on `main`). It builds the Docker image with the GitHub Actions layer cache,
then runs in the container, as the runner's user:

1. `pytest -q`: the whole suite except the slow tests, as on your laptop;
2. `python -m glow.db migrate`, then `python -m glow.doctor`: only its `footage` WARN is allowed; any other WARN or
   ERROR fails the job.

The run's summary page lists how many tests passed, were skipped (and why), xfailed, xpassed, failed and errored
(counted as pytest's own last line counts them, printed below), and which ones failed.
Once branch protection on `main` requires `backend` (a repo admin sets it), a red check blocks the merge. It needs
no secrets. It takes about 7 minutes (9 when the image's layers change), most of it the tests.

**Not covered by CI, run it yourself before merging changes to the agents, the renderer or `glow.verify`:** the test
footage is not in git, so every `needs_footage` test is skipped in CI (about 190: SYNC, SENT, POW, HOOK, the renders and
their checks), and so are the slow tests. Get the footage (step 4 above, or the archive in `docs/onboarding.md`), then
`docker compose run --rm glow pytest` (about 16 minutes on a 16-core laptop) and
`docker compose run --rm glow pytest -m slow`.

### Accounts

Fans sign up and sign in with an email and a password (`POST /api/auth/signup`, `/api/auth/login`, `/api/auth/logout`,
`GET /api/me`; contract in `docs/planning/user-stories-plan.md`, BE-02). Staff accounts cannot be made by signing up;
the team makes them with `glow.users`:

```bash
docker compose run --rm glow python -m glow.users add-staff --email ana@example.com --name "Ana"   # asks for the password twice
docker compose run --rm -T glow python -m glow.users add-staff --email ana@example.com             # no terminal: prints a random one, once
docker compose run --rm glow python -m glow.users list                                             # emails are shown masked
docker compose run --rm glow python -m glow.users set-password --email ana@example.com            # also signs out everywhere and ends a lockout
```

- The session is the `glow_session` cookie (HttpOnly, SameSite=Lax, 30 days). On the server, behind HTTPS, set
  `GLOW_HTTPS=1` so the cookie is also `Secure` (browsers then send it over HTTPS only; leave it unset on the laptop).
- Logins are limited to 5 attempts per email and 20 per IP in 15 minutes; sign-up answers "email already taken" at
  most 10 times per IP in 15 minutes. Both then answer `429 too_many_attempts` with `Retry-After`.
- Where thousands of fans share one public IP (festival Wi-Fi, mobile carrier NAT), raise the per-IP limits in the
  server's environment, e.g. `GLOW_LOGIN_MAX_PER_IP=500` and `GLOW_SIGNUP_MAX_TAKEN_PER_IP=200`.
- The IP is the client's, not Docker's gateway: uvicorn runs with `--proxy-headers --forwarded-allow-ips="*"`
  (`docker-compose.yml`, `Dockerfile`) and takes it from `X-Forwarded-For`. Trusting every forwarder is safe only
  because the port is published on 127.0.0.1: **the host's reverse proxy must overwrite `X-Forwarded-For`** (nginx:
  `proxy_set_header X-Forwarded-For $remote_addr;`), never append to it, or a client could choose its own IP.
  GLOW does not read the header itself.
- The API takes JSON only (`Content-Type: application/json`, at most 16 KB): anything else is refused, so another
  website's form cannot sign a visitor into someone else's account.
- Passwords are stored only as scrypt hashes, session tokens only as SHA-256; logs show emails masked (`a•••@gmail.com`).

### Terms

Every fan accepts GLOW's terms at sign-up (`terms_version`), and again when they change (`GET /api/terms`,
`POST /api/terms/accept`; contract in `docs/planning/user-stories-plan.md`, BE-20). Until then a signed-in fan's
uploads get 403 `terms_not_accepted`; staff are not asked.

- One Markdown file per version in `data/terms/`, named after the day it is published: `2026-12-12.md`. It starts with
  `title`, `summary`, `usage_clause` (the festival may use any GLOW video) and `draft` between two `---` lines.
- **To publish a new version:** add `data/terms/YYYY-MM-DD.md` (a later day than the current one) and restart the API.
  The newest file is the current version, so every fan is asked to accept it at their next visit.
- Never edit, rename or delete a version fans have accepted: their acceptances refer to it by name. (A version removed
  by mistake no longer counts: its fans are asked for the current one.)
- A broken version file (impossible date, missing field, `usage_clause` / `draft` not `true` / `false`) stops the API
  at startup, with the file's name in the error. Other files in `data/terms/` (`README.md`, editor backups,
  `.DS_Store`) are skipped with a warning in the log.
- Staff may repost a fan's clips (BE-15) when the newest version the fan accepted has `usage_clause: true`.
  **The draft counts as consent until the legal text arrives; decide before real fans sign up** (Q19, risk R2).

### Password reset

A fan who forgot their password asks for a link (`POST /api/auth/password-reset`), gets it by email, and sets a new
password with it (`POST /api/auth/password-reset/confirm`; contract in `docs/planning/user-stories-plan.md`, BE-21).

- The answer is always `202 {"sent": true}`, whether or not the account exists. Before answering, GLOW only checks
  the email's format. Finding the account, the hourly limit, the link and the email all happen after the answer, so
  its timing does not reveal the account either.
- At most 3 links go to one email per hour; further requests send nothing and get the same answer.
- A link works once, for 30 minutes, and a newer link voids the older ones once its email has gone out. An unknown,
  used or expired link gets `410 reset_link_expired`.
- A new password signs the account out everywhere and signs in the browser that set it.
- The database keeps only the SHA-256 of the link's token; logs show emails masked and never the link.

**In development** nothing is sent: without `GLOW_SMTP_HOST` the API prints each email, link included, in its output
(a block starting with `GLOW email · console provider`). Open that link in the browser.

**On the server** GLOW sends through SMTP, which almost every email provider offers. The provider is not chosen yet
(planning question Q16). Put these variables in the server's git-ignored env file, never in the repo:

| Variable | Default | |
| --- | --- | --- |
| `GLOW_SMTP_HOST` | unset: print emails instead | the SMTP server |
| `GLOW_SMTP_PORT` | `587` | 587 (or any port but 465): STARTTLS; 465: TLS from the start |
| `GLOW_SMTP_USER`, `GLOW_SMTP_PASSWORD` | unset: no login | the SMTP login |
| `GLOW_MAIL_FROM` | required with `GLOW_SMTP_HOST` | the sender, e.g. `GLOW <noreply@example.com>` |
| `GLOW_PUBLIC_URL` | `http://127.0.0.1:5173` | the web app's address, used in the link: `<GLOW_PUBLIC_URL>/#/reset/<token>` |

- **If sending fails,** GLOW tries once more and logs the failure (masked email, error type).
  - The link that was not sent is deleted. It does not count towards the 3 per hour, and the link already in the
    fan's inbox keeps working.
  - The fan's answer does not change.
- **An HTTPS server (`GLOW_HTTPS=1`) sends no reset email** until both `GLOW_SMTP_HOST` and an `https://`
  `GLOW_PUBLIC_URL` are set. Until then it logs `password reset needs GLOW_SMTP_HOST on an HTTPS server` (or the same
  for `GLOW_PUBLIC_URL`). This keeps working links out of the server's log and away from the development address.
- **A broken SMTP setup** (missing `GLOW_MAIL_FROM`, a bad port) is logged at the first reset request, not when the
  server starts.
- **Every email goes to exactly the address it names.** An address such as `x<victim@corp.ro>` is refused before
  anything is sent.
- **Non-ASCII addresses** (`ștefan@exemplu.ro`) need a provider with SMTPUTF8 support: a follow-up for Q16.

### Crews

Fans make a crew with their friends, share its invite code, and join with it (`/api/groups`; contract in
`docs/planning/user-stories-plan.md`, BE-10). Crews are the base of CREW edits (BE-11, BE-13).

- `POST /api/groups` `{"name", "festival"}` creates a crew; its creator is the owner. `GET /api/groups` lists mine and
  `GET /api/groups/{id}` shows one (only to its members).
- The invite code has 8 characters with no look-alikes (no 0/O, no 1/I/L), shown as `K7Q2-9MZD`; it is accepted in
  any case, with or without the dash. `GET /api/groups/invite/{code}` previews a crew; `POST /api/groups/join`
  `{"invite_code"}` joins it.
- A crew has at most 8 members. Two fans joining for the last place at the same moment cannot both get in.
- `DELETE /api/groups/{id}/members/me` leaves. If the owner leaves, the longest-standing member becomes the owner;
  the last member to leave deletes the crew.
- Members without a display name show as `Fan #<last 4 of their id>`, never with their email.

### TikTok posts

GLOW never posts. The fan posts their clip on TikTok, then links the post to the clip (`glow/posts_api.py`, checks in
`glow/posts.py`; contract in `docs/planning/user-stories-plan.md`, BE-06).

- `POST /api/clips/{id}/posts` `{"url": "<the link, or TikTok's whole share text>"}` links a finished clip's post:
  `201` with the Post. The link is stored in canonical form, `https://www.tiktok.com/@<user>/video/<id>`;
  `vm.`/`vt.tiktok.com` short links are resolved first.
- Errors: `400 not_a_tiktok_video` (no TikTok video link: another site, a lookalike host, a profile, a photo post);
  `404 not_found`; `409 clip_not_finished`; `409 already_linked` (the clip already has a post, or the video is linked
  to a clip already); `422 tiktok_video_unavailable` (TikTok refuses, or the video's page says it does not exist);
  `504 tiktok_unreachable` (TikTok does not answer within 5 s).
- GLOW only ever fetches TikTok's own hosts, follows at most 3 redirects (each checked before it is followed), and
  gives TikTok 5 s.
- `DELETE /api/clips/{id}/posts/{post_id}` unlinks (`204`). `GET /api/clips` and `GET /api/clips/{id}` carry `posts`.
- Every Post carries `clip_id`, `origin` (`"glow"`, or `"external"` for a TikTok made without GLOW, below) and
  `festival` (a GLOW post's is its clip's).
- A link does not prove the fan owns the post: `verified` stays `false` until the fan connects TikTok (BE-08).
- **The existence check is best effort.** TikTok's oEmbed answers a real video and a made-up id alike (checked live on
  2026-12-12), so GLOW also reads the video's own page: `statusCode` 0 links the post with `"checked": true` (author
  and caption from the page when oEmbed has none), any other code is 422, and a page GLOW cannot read (a captcha, a
  changed page, a timeout) still links the post, with `"checked": false`. Perks count only checked or verified posts
  (BE-09 enforces that).

### Post stats

GLOW follows the views, likes, comments and shares of a linked TikTok post (contract in
`docs/planning/user-stories-plan.md`, BE-07; code in `glow/stats.py` and `glow/stats_api.py`).

- `GET /api/clips/{id}/posts/{post_id}/stats` gives the latest numbers, their history (the latest 200, oldest first),
  the last error and the next refresh. Every number carries its `source`: `"simulated"` or `"tiktok"`.
- `POST /api/clips/{id}/posts/{post_id}/refresh` fetches now, at most once a minute per post: otherwise
  `429 refresh_too_soon` with `retry_after_s`.
- `GET /api/me/stats` adds up the latest numbers of my linked posts; `"simulated": true` when any of them is simulated.
- The first snapshot is taken when the post is linked. Then a job started with the API refreshes active posts linked
  in the last 30 days, every 15 minutes, in batches of 20, outside the editing worker. Snapshots are never deleted.
- Until TikTok connect exists (BE-08), the numbers can only be **simulated**: a fixed growth curve per video, labelled
  everywhere. Without `GLOW_STATS_SIMULATED=1` a linked post has no stats.

| Variable | Default | What it does |
| --- | --- | --- |
| `GLOW_STATS_SIMULATED` | unset: no simulated stats | `1`: posts that TikTok does not serve get simulated stats (the demo) |
| `GLOW_STATS_REFRESH_S` | `900` | seconds between two refreshes of a post; e.g. `30` to watch the job work |

`docker compose run --rm glow python -m glow.stats <video id>` prints a video's simulated numbers over 30 days.

### TikToks made without GLOW, and the comparison

Fans can also follow the festival TikToks they posted without GLOW, so staff can compare them with GLOW's posts
(`glow/posts_api.py`, `glow/origin_insights_api.py`; contract in `docs/planning/user-stories-plan.md`, BE-16). These
posts are for analysis only: they never count for perks (team decision Q15) and stay out of `/api/me/stats`.

- `POST /api/posts` `{"url", "festival"}` follows one: `201` with the Post, `"origin": "external"`, `"clip_id": null`.
  The same checks as a clip's link (`400 not_a_tiktok_video`, `422 tiktok_video_unavailable`, `504 tiktok_unreachable`,
  `checked`), and the first stats snapshot at once. `400 unknown_festival` without a known festival;
  `409 external_post_limit` past 50 per fan.
- A video is followed once, whatever its origin: following a video already linked to a clip is `409 already_tracked`,
  and linking a followed video to a clip is `409 already_linked`. To move it to a clip, stop following it first.
- `GET /api/posts?origin=glow|external|all&limit=20&before=<cursor>` lists my followed posts, newest first, each with
  its `latest` snapshot and `source`; `next` is the cursor of the next page.
- `DELETE /api/posts/{post_id}` stops following a post made without GLOW (`204`, its snapshots go with it). A GLOW
  post answers `409 use_clip_unlink`: unlink it from its clip.
- `GET /api/posts/{post_id}/stats` and `POST /api/posts/{post_id}/refresh` serve every followed post, with the
  bodies and errors of BE-07. The clip paths above are their aliases, for that clip's post.
- The refresh job and the providers treat these posts exactly like GLOW posts: active, linked in the last 30 days,
  every 15 minutes; simulated with `GLOW_STATS_SIMULATED=1`, TikTok's once the post is verified (BE-08).
- Staff: `GET /api/staff/insights/origin?festival=<id>&source=real|simulated` gives, per origin, the number of posts
  and the median views and shares of their latest snapshots, `low_sample` under 5 posts, and `vs_external` (GLOW's
  median views over the others', null unless both groups have 5). `real` counts verified posts whose latest numbers
  come from TikTok, so it stays empty until TikTok connect; `simulated` (the default) is labelled. Staff see only
  these aggregates, never a fan's posts.

### Perks

Fans unlock perks for posting their GLOW clips (contract in `docs/planning/user-stories-plan.md`, BE-09; catalogue in
`data/perks.json`; code in `glow/perks.py` and `glow/perks_api.py`).

- `GET /api/me/perks[?festival=<id>]` lists the fan's `unlocked` perks (title, description, the `code` of a festival
  perk, `demo`, the clip that unlocked it) and the `locked` ones with their rule and `progress`
  (`{"current": 2, "target": 3, "unit": "nights" | "views"}`). Without `festival`, every festival's perks;
  `400 unknown_festival` for an unknown id.
- `GET /api/me` adds `"badges": [{"perk_id", "title"}]`.
- Perks unlock on rules GLOW can trust, checked after a link, after each stats refresh and at the end of each run:
  the first linked post of a festival, a number of different nights with a finished edit, a views threshold. A post
  counts only if it is checked or verified; posts made without GLOW never count. Staff picks and crew edits come
  with BE-15 and BE-13.
- **DEMO:** a festival perk is a placeholder until the festival approves it, and views count for real only on TikTok's
  own numbers for a verified post. Either way the perk shows `"demo": true` and its code is never given at the festival.
- A perk unlocks once per fan and is never taken back. Festival perks get an 8-character code that staff redeem.
- **Staff redeem codes** (`glow/perk_codes_api.py`, staff only: a fan gets `403`):
  - `GET /api/staff/perks/{code}` answers `{"code", "perk": {"perk_id", "title", "festival"}, "status": "valid" |
    "used" | "demo", "used_at", "used_by": {"display_name"} | null}`, or `404 invalid_code`.
  - `POST /api/staff/perks/{code}/redeem` marks it used, once: `200` (same body, `"used"`), `409 already_used` (with
    `used_at` and `used_by`), `409 demo_code` (a DEMO perk is never given), `404 invalid_code`.
  - Codes are case-insensitive; spaces and dashes are ignored (`k7q2-9mzd`). Each staff member may make 30 checks a
    minute (`429 too_many_checks`, `Retry-After`). The fan's `GET /api/me/perks` then shows the code's `used_at`.
- **Priority lane:** a fan who unlocks it gets their clips edited first until the end of that event night (or the next
  06:00 in Romania when that end is unknown or past). At least every second clip the worker starts is a normal one.

### TikTok connect: demo mode for now

Real TikTok connect (BE-08: OAuth, tokens, real numbers) is not built yet: it needs the TikTok developer app
(`docs/tiktok-app-setup.md`) and the HTTPS domain `glow.grosu-development.com`, whose callback will be
`https://glow.grosu-development.com/api/tiktok/callback`. Until then a labelled **DEMO stand-in** keeps every TikTok
screen working without ever calling TikTok (`glow/tiktok.py`, `glow/tiktok_api.py`):

- `GLOW_TIKTOK_DEMO=1`: "Conectează TikTok" (`GET /api/tiktok/connect`) connects a dummy account from
  `data/demo/tiktok_demo.json` ("GLOW demo (simulat)") and returns to `/#/clips?tiktok=connected`;
  `DELETE /api/tiktok` disconnects. `GET /api/me` shows it: `"tiktok": {"available", "connected", "display_name",
  "status", "demo": true}`. The demo never marks a post verified and never makes a number real: stats stay
  simulated and views perks stay DEMO.
- Otherwise: `available: false`, and connect answers `503 tiktok_not_configured`.
- `docker-compose.yml` turns on `GLOW_STATS_SIMULATED=1` and `GLOW_TIKTOK_DEMO=1` for the demo. A real server sets both
  to `0` in its env file. The tests ignore them (`tests/conftest.py`).

### Events and reference recordings

Staff create an event (festival, stage, night, times, optional set list) and upload its long reference recording
(`/api/staff/events`; contract in `docs/planning/user-stories-plan.md`, BE-17; code in `glow/events.py`). Fans can
upload clips of an event only once its reference is `ready`.

- Uploads go to `runs/references/<event>/<reference>/`, at most 10 GB, streamed to disk. GLOW then processes the file
  once on its own thread: sound check, a normalised copy when the sound starts over 0.15 s after the picture, sha256 and
  SYNC's fingerprint (cached in `runs/cache/ref/`). A new upload replaces the reference once it is `ready`: while it
  uploads or is processed, and if it fails, fans keep the old one. The old file stays.
- No `recording_started_at` at upload: the recording starts when the event does, and moves with a change of the event.
- `GLOW_REF_WARM=audio48k,music` also fills those parts of the reference cache for the whole recording at upload.
  Off by default: it costs disk (measured on a 1-hour reference in BE-17's PR) and fan clips fill it anyway.
- **Development seed:** unless `GLOW_ENV=production`, an empty database gets the SIMULATED test event of
  `footage/metadata.json` (Beach, Please! 2026, night 4, labelled "simulated"), with `footage/official/stage_cam.mp4` as
  its reference as soon as that file is there (processed at startup). Its recording starts at 00:40:59 on 10 July
  (local time), so the web app's example clips (00:41 to 00:44) fall inside it.
- **On the server:** put `GLOW_ENV=production` in the server's git-ignored env file, next to `GLOW_HTTPS=1` and the
  `GLOW_SMTP_*` variables. Neither `docker-compose.yml` nor the `Dockerfile` sets it, and without it a server started
  on an empty database shows fans the simulated test event.

### Good to know

- `docker compose run --rm glow <command>` runs one command in a fresh container and removes it afterwards.
  The repo folder is shared with the container, so it reads your files and writes results next to them.
- Linux: if `id -u` is not 1000, run `export UID; export GID=$(id -g)` first, so the files the container writes
  belong to you.
- The database file is `runs/glow.sqlite3` (not in git). The `GLOW_DB` environment variable puts it elsewhere, e.g.
  `docker compose run --rm -e GLOW_DB=runs/try.sqlite3 glow python -m glow.db migrate`; the tests use a temporary file.
- Is the EDL right? `docker compose run --rm glow python -m glow.edl check <edl.json>` lists every problem in plain words.
