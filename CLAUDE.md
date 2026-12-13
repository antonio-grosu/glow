# GLOW — project context for Claude Code

Read this file fully before doing anything in this repo. It is the single source of truth for what we are building and why.

## 1. What GLOW is (one paragraph)

GLOW is a multi-agent AI system that turns every video a fan films at **Beach, Please!** and **NIBIRU** (two festivals in Costinești, Romania, run by Andrei "Selly" Șelaru) into a clip that looks edited by the festival's own content team, **while keeping the fan's real emotion**. A fan uploads a clip in **GLOW's own app**, a standalone platform (not part of any existing festival app). GLOW, the orchestrator agent, sends the clip through specialised child agents that sync it to the concert, find the emotional peaks, mix in the festival's official cameras (stage, drone) and cut it in the festival's style. How the platform around the agents works (accounts, terms, reference recordings, posting, stats, perks, staff) is in section 12.

## 2. Hackathon context

- Event: **HACKSTAGE**, 24-hour hackathon, 12–13 December 2026, HALO Events, Bucharest. Organiser: Global Records Group.
- Our challenge: **Fans & Audience** ("more reach, more views, more engagement"). Every feature and every demo moment must show how GLOW increases reach, views and engagement; the festival (cameras, thousands of fans filming the same moment) is what makes it unique.
- AI use is mandatory. Finalists demo **live** in front of an 11-person jury that includes Selly (CEO Beach, Please!), Ștefan Lucian (CEO Global Records), Mihai Ionică (web developer for NIBIRU / Beach, Please!), founders of Bible Chat, The Motans and others.
- The organisers allowed us to start coding before the event.
- Winning = a product the festival organisers want to use **immediately**. Business value and the idea matter more than code polish. The demo must work on stage.

Our product summary (based on our registration text, updated: GLOW is now a standalone platform):

> GLOW turns every fan video from Beach, Please! and NIBIRU into a clip that looks edited by the festival, keeping the fan's real emotion. Problem: fans film all night, but clips are shaky, noisy and long, so few get posted and reach is low. In the GLOW app, AI agents fix that: SYNC finds song and second, SENT amplifies real screams and singing, POW cuts to stage and drone cams, HOOK opens with the peak, CREW merges friends' angles, CHOIR makes one clip from thousands of phones, DIRECTOR clips official cams, ECHO learns what performs. Result: more posts, more views, reach built by fans.

## 3. Problem and result (what every decision must serve)

- **Problem:** hundreds of thousands of people film every night (Beach, Please! 2026 had 600,000+ participations over 5 days; NIBIRU runs 74 days in 2027). Most clips are shaky, too long, noisy, with strangers talking over the music. Few get posted; those that do get little reach. The festival loses its most authentic, cheapest marketing, and no human team can edit millions of fan clips.
- **Result we promise:** more clips posted, more views per clip, festival reach built by its own audience, measurable through the views, likes, comments and shares of the posted clips (completion rate is not available from TikTok's public API and is never shown). Artists also get fan content per song (via CHOIR).

## 4. Non-negotiable product principles

1. **Emotion first.** People share feelings, not footage. The edit is built around the fan's emotional peaks (screaming at the drop, singing the chorus with the crowd, tears, laughing with friends).
2. **Authenticity.** The fan's own footage is the spine of the clip (target **60–70% of duration**). Official cameras are used only (a) when the fan's footage is unusable (dark, blocked, too shaky) or (b) at big moments (the drop, pyro, drone wide shot) to show scale, then we return to the fan.
3. **Nothing is faked.** We may raise or lower existing sounds (fan's voice, concert, nearby chatter). We never add screams, crowd noise or reactions that did not happen. We never generate fake footage of real people.
4. **Privacy.** No face recognition or identification. Security/CCTV cameras are never used as content sources. Assume a share of attendees are minors (14–18). Blurring strangers' faces is a planned feature.
5. **Honest demo.** Anything simulated (ECHO's performance data, "thousands of phones") is labelled as simulated in the UI and in the pitch.

## 5. Agents

GLOW runs the child agents in this order: **SYNC → SENT → POW → HOOK**, with CREW / CHOIR / DIRECTOR as alternative flows, and ECHO as the learning loop. SENT runs before POW because emotion decides which moments matter; POW decides where to switch angles around them.

| Agent | Input | Output | How (first version) |
| --- | --- | --- | --- |
| **GLOW** (orchestrator) | uploaded fan clip(s) + event metadata | final rendered clip + edit report | Runs the agents, then asks an LLM (tool calling) to produce an **Edit Decision List** (EDL, JSON) from their outputs within the principles above. Validates the EDL, then renders. |
| **SYNC** | fan clip audio, the event's reference recording (uploaded by staff, section 12; there is no mixing-desk recording), set times | offset (seconds) on the master timeline, status `ok` / `unsure` / `not_found`, confidence, artist/song/section | `glow/agents/sync.py`. (1) Rhythm fingerprint (onset strength, 100/s) slid over the whole reference: 8 candidate places, since music repeats every bar. (2) GCC-PHAT on the 48 kHz sound picks among them and gives the exact sample; it compares phase, not loudness, so a phone mic that cuts the bass does not shift it (plain correlation was ~12 ms off on short clips). (3) Three parts of the clip must agree within 2 ms. Not `ok` means the validator refuses official cutaways for that clip. Measured on the synthetic footage: all 6 phones, a 3 s clip, noise up to 10 dB louder than the music, a cheap phone mic and a 1-hour reference are all found within 0.13 ms; a repeated chorus is `unsure`; reversed, other-performance and unrelated clips are `not_found`. About 3 s per clip; a 1-hour reference is fingerprinted once (about 14 s) and then cached. |
| **SENT** (sentiment/emotion) | fan clip audio + SYNC result (reference) | emotion timeline (per 0.5 s: scream, singing, cheering, speech, energy), events with 10 ms edges, ranked peaks, mix plan for the near sound, slow-motion suggestion, `near.wav` | `glow/agents/sent.py`. (1) Separation: SYNC says what the speakers played; per frequency the phone's colouring of it is estimated over 3 s and subtracted, plus a Wiener mask. What is left is the sound **near the phone** (the fan and the people around), like echo cancellation. (2) Measurements per 0.5 s: near level vs the clip's usual level and vs the music, pYIN pitch and voicing, pitch steadiness, 3–8 Hz syllable rhythm, flatness. (3) **Rules** in `CLASSIFIERS["rules"]`, explainable; a model (YAMNet on `near.wav`) can plug into the same interface and be compared with `--eval`. Mix plan on the near sound: scream +4 dB, singing +3 dB, nearby talking −8 dB; the concert is never touched and nothing is added. "Noisy" recordings (near louder than the concert) get no talking or cheering labels. Measured on the synthetic footage: 8/8 screams found, onset within 10–20 ms, 0 invented; singing IoU 0.72–0.99; talking IoU 0.91; top peak = the second-drop scream on every phone; near sound 8–11 dB closer to the clean voice than the raw phone; cheering is the weakest label (IoU ≤ 0.27). A +4 dB near lift raises the fan's voice +3.95 dB and the phone's music (incl. the crowd around) ~+1 dB. About 1–3 s per clip. Voices in the test footage are synthetic: re-check on real voices. |
| **POW** (point of view) | SYNC result, SENT peaks + mix plan, the official cameras with their role (`footage/metadata.json`: `close` = stage, `wide` = drone, `crowd` = behind the artist), style guide | the window of the clip and its shots as an EDL (every segment with its reason), `pow.json` + `pow.png` | `glow/agents/pow.py`, rules from `style/beachplease_style.md` §4 on two measurements. (1) `glow/music.py` hears the beats (librosa's tracker, tempo folded into 90–180 BPM, a straight grid fitted, its phase on a 1 ms envelope) and the drops (bass of the next 4 beats ≥ 5 dB over the 4 before, and as loud as the loudest section around) in the reference sound, or in the phone's own sound if SYNC is not sure. (2) `glow/look.py` measures the fan's picture per frame: shake (2D phase correlation), hidden (4×4 zones that lose their detail and light vs their 8 s median: a hand or a head in front of the lens), darkness. Rules: one continuous window from beat to beat whose length comes from the content (per half second: emotion + 0.3 × energy − talking − 0.35; a bar of build-up before the first moment; peaks never cut in two; up to 3 minutes); the fan's picture by default; official cameras only (a) over an unusable picture (stage cam, on whole beats) and (b) at a drop (2 beats of the fan, then 2 beats of drone / crowd cam letterboxed, alternating); SENT's slow motion if that picture is usable; the near-sound gain changes exactly where SENT's mix plan does; fan ≥ 60%. SYNC not `ok`: no official camera, unusable parts cut out on the beat. Measured on the synthetic footage: beats within 6.4 ms of the true grid (8 ms from the phone alone), both drops found, none invented; fan_01's blocked view found exactly where it was labelled by eye (14.40–14.93 s), nothing on the 5 clean phones; hard cases (dark, blocked, violent shake, camera flashes) right; fan_01: window 7.4–24.0 s → a 16.6 s clip, 86% fan, drone at drop 1, stage cam over the blocked view, slow motion on the scream, crowd cam at drop 2; all 6 renders pass every `glow.verify` check. 2.4–3.6 s per clip. Not yet checked on real phones or real music. |
| **HOOK** | SENT peaks, POW's EDL + beats + drops + LOOK, SYNC (artist, song, sections), metadata (festival, place) | POW's EDL with the strongest 1–2 s first + an opening caption, `hook.json` | `glow/agents/hook.py`. A flash-forward: the first SENT peak inside POW's window whose fan picture is usable, from the beat at its start, whole beats, 1–2 s (a bar when it fits), the fan's own view; then POW's edit plays unchanged and the moment comes again in its place (with POW's slow motion). Caption in Romanian, "POV: …", from templates per kind of moment (scream at a drop, scream, singing in the chorus, singing, cheering) filled only with measured or given facts (artist and song only when SYNC is `ok`); picked by a hash of the clip name (same clip, same caption; different clips, different captions); ≤ 90 characters, ≤ 3 lines, every character drawable; on screen as long as it takes to read (15 characters/s), at least the hook, at most 3 s. Milestone 6: the LLM writes better captions from the same facts. Measured on the synthetic footage: the top moment (the scream at the drop on all 6 phones) now starts at 0.06–0.07 s instead of 6.9–12.1 s; every render passes `glow.verify` (the sound jump after the hook has no click). 0.03 s per clip. Whether the captions sound natural: judged by the team. |
| **CREW** | 2+ fan clips of the same moment (friends) | multi-angle EDL | SYNC every clip to the same timeline, then cut between friends' angles. |
| **CHOIR** | many fan clips of the same moment | one clip made from many phones (fast montage or mosaic grid) | SYNC all clips, group by song section, montage on the beat. For the festival's and the artist's accounts. |
| **DIRECTOR** | the official cameras with their role and the set list (`footage/metadata.json`), the reference camera's sound | a moment library (`director.json`: every moment with its time, kind `drop` / `pyro` / `crowd_peak` / `chorus`, camera, score and reasons, plus what each rule found) + `director.png`, and the top moments as vertical highlights: EDLs in the `official_highlight` mode, rendered and checked by `glow.verify` | `glow/agents/director.py`, explainable rules; the metadata's drop and pyro times are never read. Drops: the music map of the reference camera's sound, set by set (a drop and its 2 bars). Pyro: sudden warm light in a camera, red minus blue brightness ≥ 4 over its 8 s median and twice that within 0.4 s (fire is orange; strobes and LED walls are white or green). Crowd peaks: the sound's 1 s energy ≥ 3 dB over its median for ≥ 1 s. Chorus: the set list, where the camera heard sound. Overlapping moments are merged: the strongest kind names it, the score adds drop 1.0, pyro 0.8, crowd peak 0.6, chorus 0.5 × strength. Highlights of the top 3: 10–20 s, every cut on a beat; a bar of build-up on the stage camera, then the moment; at each drop 2 beats of a scale camera letterboxed (the one that saw the pyro first, then the other of drone / behind), 2 of the stage, 2 of the other; the stage holds ≤ 12 beats; the sound is the reference camera's own, nothing added. Measured on the synthetic cameras: both drops within 1 ms (9.999, 20.401 s); both pyro starts within 0.04 s (10.00, 20.37 s; they end at 12.8 and 23.2 s, when the generator's flames and light go out, 1.2 s after the last burst may start); crowd peaks only in the two drop sections, merged into the drops; the chorus 14.0–19.6 s; nothing invented. On this mix the crowd is 10–15 dB under the music, so a crowd peak is in fact the loud music, not the crowd. 3 highlights of 10.0 s, 4 cuts each, pass every `glow.verify` check (sound 0.0 ms off, −15.0 LUFS). A silent recording gives no moments. Moments in 6 s; render + verify 30–50 s per highlight. Not yet checked on real cameras. |
| **ECHO** | performance data per clip (views, likes, comments, shares) | updated style/edit parameters | **Simulated** for the demo: mock dataset of past clips with views; simple bandit/regression over edit parameters (cut length, % official footage, hook type). Labelled as simulated. |

## 6. Edit Decision List (EDL) — schema v1

GLOW and the agents communicate through this JSON. The renderer only reads the EDL. Source of truth: `glow/edl.py` (Pydantic model; `python -m glow.edl schema` prints the JSON Schema used for the LLM tool call). Example: `demo/fan_01.edl.json`.

```json
{
  "version": 1,
  "output": {"width": 1080, "height": 1920, "fps": 30, "max_duration_s": 30},
  "sources": {
    "fan:fan_01.mp4":     {"path": "footage/fans/fan_01.mp4",     "kind": "fan",      "master_offset_s": 1.0},
    "official:drone.mp4": {"path": "footage/official/drone.mp4", "kind": "official", "master_offset_s": 0.0}
  },
  "audio": {"source": "fan:fan_01.mp4", "loudness_lufs": -15},
  "segments": [
    {"source": "fan:fan_01.mp4", "in_s": 19.4, "out_s": 21.0, "speed": 1.0, "layout": "fill",
     "reason": "HOOK: strongest scream peak, second drop", "audio": {"gain_db": 0}},
    {"source": "official:drone.mp4", "in_s": 10.0, "out_s": 10.8, "speed": 1.0, "layout": "fill",
     "reason": "scale shot at the drop", "audio": {"gain_db": 0}}
  ],
  "overlays": [
    {"type": "text", "text": "POV: drop-ul la Yeat și tot Costineștiul sare", "start_s": 0, "end_s": 1.9, "position": "top"},
    {"type": "logo", "festival": "beachplease", "start_s": 0, "end_s": 2.4}
  ]
}
```

- `in_s` / `out_s` are seconds inside the segment's own file. `master_offset_s` places each file on the concert's master timeline: SYNC fills it for fan clips, `footage/metadata.json` for official cameras.
- `layout`: `fill` crops to full screen; `letterbox` puts the whole 16:9 frame on black (the festival's POV letterbox format).
- `speed` slows or speeds up the picture only; the sound stays real time.
- `metrics` (`fan_pov_ratio`, `duration_s`, `cuts`) are computed by `compute_metrics()`, never trusted from the file.
- Per-segment `gain_db` changes the volume of audio.source's whole recording (the fan's; the official camera's in an official highlight) during that segment, from -24 to +6 dB. A +4 dB whole-track boost on a scream that is already at the recording's maximum only hits the limiter (+0.8 to 1.7 dB survives), so the fan's voice is raised with the near sound instead.
- `audio.near_stem` (SENT's `near.wav`, same timing as the fan clip) and per-segment `audio.near_gain_db` (-24..+9 dB) raise or lower only the sound near the phone. The renderer plays `fan + k·near` with `k = 10^(near_gain_db/20) − 1`; `glow.verify` fits `out = a·(fan − near) + b·near` and checks that b/a equals the plan within 1 dB. `glow.edl.apply_mix_plan(edl, sent)` copies SENT's plan into an EDL. There is deliberately no "concert up": raising the concert would mean adding official sound to the fan's clip.
- How long a clip is comes from the fan's moments (POW decides). `output.max_duration_s` defaults to the ceiling, 180 s (`PLATFORM_MAX_S`): YouTube Shorts stop at 3 minutes, and Instagram does not recommend Reels over 3 minutes to people who do not follow the account (TikTok allows 10).
- `compute_metrics()` counts a cut only where the picture changes. A shot may be split into consecutive segments (same file, next frame) where only the near-sound gain changes, or where it goes into slow motion.
- Where consecutive segments' sound runs on (the next starts exactly where the previous ended, as in POW's edits), the renderer takes it in one piece and a gain change is a 20 ms ramp; 10 ms fades only where the sound jumps to another moment. (Fades at every cut had dipped the music 10–12 dB at each beat.)
- `validate()` checks every rule below and returns plain-language problems; the LLM gets them back to fix its EDL. Rules:
  - fan footage is at least 60% of the clip;
  - the clip lasts at most `max_duration_s`;
  - sources are `fan` or `official` only, so never CCTV;
  - cuts stay inside the files;
  - the soundtrack source is a fan clip, and the fan was recording at every moment used.
- `purpose` (BE-25): `fan_edit` (the default, so EDLs without it are fan edits with the rules above) or `official_highlight`, DIRECTOR's clips made only from the official cameras. In an official highlight the 60% rule does not apply; instead every source is `official`, `audio.source` is the official camera whose own sound plays (taken at the same concert moment as every picture, as the fan's sound is), that camera was recording at every moment used, and there is no near stem or `near_gain_db`. The renderer and `glow.verify` work the same way on it, against that camera's sound. Example: `demo/official_drop.edl.json`.

Rule: In a fan edit, the audio track of the final clip stays continuous from the fan's recording (re-mixed), even when the picture switches to an official camera. This keeps the clip authentic and in sync. For every segment the renderer plays the fan audio of the same concert moment as the picture. An official highlight plays its official camera's own sound (audio.source) the same way, at the same concert moment as every picture.

## 7. Tech stack (suggested, can change)

- **Docker** (`Dockerfile`, `docker-compose.yml`): Python 3.12 + ffmpeg 7 + fonts, identical on Linux, on the team's Macs (Apple chips) and on the server. Every Python command runs in the container: `docker compose run --rm glow <command>`. See `README.md`.
- Python, FastAPI backend, CLI scripts first: `python -m glow.run footage/fans/fan_01.mp4` runs SYNC → SENT → POW → HOOK → EDL → render → verify (`glow/orchestrator.py`; the LLM step of milestone 6 goes there).
- Audio: ffmpeg, librosa, numpy/scipy, an audio event model (YAMNet or PANNs).
- Video: ffmpeg filtergraphs (preferred for speed) or MoviePy; vertical 9:16 output.
- LLM: Claude API with tool calling for GLOW's planning step.
- Frontend: GLOW's own web app (standalone platform): upload page, each agent's progress shown live, before/after player.
- Hosting:
  - by the end of the hackathon GLOW runs on a server (same Docker image);
  - the same image also runs locally on a laptop, as the live-demo fallback if the venue Wi-Fi or the server fails.
- Target: one 30–60 s fan clip processed in under 2 minutes. Measured on a 16-core Linux laptop: the whole chain on a 10–24 s test clip takes 14–24 s (rendering a 17 s edit about 7 s); a 2-minute clip renders in about 55 s.
- Sound master: the target is -15 LUFS, set by the EDL's `audio.loudness_lufs`, measured with the ITU BS.1770 meter (ffmpeg `ebur128`, the same one `glow.verify` uses; `loudnorm`'s own reading was up to 1.1 dB off on 10 s clips). A 4x-oversampled peak limiter keeps the master around -2 dBTP. The soundtrack is test-encoded to AAC first: if the decoded true peak goes over -1 dBTP (sharp hits on a clip that needs a lot of gain), the limiter's ceiling is lowered by the excess. At -14 LUFS the limiter squashed the drops by 1–2 dB.

## 8. Repo layout (target)

```
Dockerfile, docker-compose.yml, requirements.txt (pinned), pytest.ini
docker-compose.prod.yml   # the server's setup on top of docker-compose.yml: code baked into the image, no --reload
.github/workflows/cd.yml  # CD: every push to main SSHes to the server, pulls main, rebuilds the container, waits for /health
glow/
  agents/   sync.py sent.py pow.py hook.py crew.py choir.py director.py echo.py
  music.py          # beats + drops heard from a recording (POW)
  look.py           # is the fan's picture usable: shake, blocked, dark (POW)
  orchestrator.py   # GLOW: runs the agents, validates, renders, verifies
  planner.py        # GLOW's LLM planning step: facts -> Claude (submit_edl tool, aliased sources) -> checked EDL, else the
                    # rules' (planner.json; GLOW_PLAN_TIMEOUT_S, default 30 s); keep_rules() when the render fails verify
  run.py            # CLI: python -m glow.run <fan clip>
  edl.py            # schema + validation (+ CLI: check, schema)
  render.py         # EDL -> mp4
  overlays.py       # caption / logo PNGs (Pillow)
  verify.py         # checks a render frame by frame and sample by sample against its sources
  media.py          # ffmpeg/ffprobe helpers
  fonts.py, doctor.py  # caption fonts; `python -m glow.doctor` environment check
  api.py            # FastAPI
  errors.py         # API error format {"detail", "code"}: ApiError + its FastAPI handler
  db.py             # SQLite (runs/glow.sqlite3, or $GLOW_DB): connect, transaction, migrate (`python -m glow.db migrate`)
  migrations/       # NNN_<name>.sql, applied in order at API startup (numbers reserved per ticket in the plan)
  auth.py           # account rules, no database: email/password checks, scrypt hashes, session tokens + cookie, login rate limit
  auth_api.py       # /api/auth/signup, login, logout, /api/me; dependencies current_user (401) and require_staff (403)
  users.py          # the users table + CLI: python -m glow.users add-staff | list | set-password
  terms.py          # versioned terms texts (data/terms/YYYY-MM-DD.md), who accepted which, has_usage_clause(user_id)
  terms_api.py      # GET /api/terms, POST /api/terms/accept; require_terms, the upload guard (403 terms_not_accepted)
  mail.py           # sending email: console provider (development) or SMTP (GLOW_SMTP_*), one retry, masked logs
  password_reset.py # reset rules, no database: token + hash, 30-minute expiry, 3 links per hour, the Romanian email
  password_reset_api.py  # POST /api/auth/password-reset (always 202) and /confirm (410 reset_link_expired)
  groups.py         # crews, no HTTP: create, 8-character invite codes, join (8 members max, BEGIN IMMEDIATE), leave
  groups_api.py     # /api/groups: create, list, detail, invite preview, join, leave (BE-10)
  group_clips.py    # crew videos, no HTTP: add (20 max, no duplicate, 5 syncing per fan), SYNC job, overlaps, can_combine
  group_clips_api.py  # /api/groups/{id}/clips: upload, video, poster, delete; /timeline (BE-11)
  crew_runs.py      # crew edits, no HTTP (route: POST /api/groups/{id}/runs above): clips of kind crew, CREW job (BE-13)
  choir_runs.py     # CHOIR runs, no HTTP: coverage of an event's part, start (BEGIN IMMEDIATE), clips of kind choir, CHOIR job (BE-24)
  choir_api.py      # staff only: /api/staff/events/{id}/choir/coverage, start, the event's CHOIR list with credits (BE-24)
  perks.py          # perks (BE-09): catalogue data/perks.json, the trusted rules, evaluate() + hooks, codes, wallet
  perks_api.py      # GET /api/me/perks (unlocked + locked with progress); badges in GET /api/me
  perk_codes.py     # perk code rules, no database: normalise a typed code, valid/used/demo, redeem once, 30 checks a minute
  perk_codes_api.py # staff only: GET /api/staff/perks/{code}, POST .../redeem (BEGIN IMMEDIATE, 409 already_used) (BE-19)
  worker.py         # the editing worker: one clip at a time, priority lane first, every second start a normal clip
  echo_api.py       # GET /api/staff/insights/edits (staff only): ECHO's median views and shares per kind of edit;
                    # /api/staff/echo/proposals, .../{version}/apply, /revert, /params: ECHO's edit settings (BE-27)
  style_params.py   # ECHO's edit settings POW and HOOK read (version 0 = today's rules, bounds); apply/revert log (BE-27)
  posts.py          # TikTok link checks, no database: first URL, TikTok's hosts only, short links (3 redirects, 5 s), oEmbed, the video's page (checked)
  posts_api.py      # /api/clips/{id}/posts: link (201 Post) and unlink a TikTok post; posts in the clip responses (BE-06);
                    # /api/posts: follow, list, stop following TikToks made without GLOW, at most 50 per fan (BE-16)
  origin_insights_api.py  # GET /api/staff/insights/origin (staff only): median views and shares with vs without GLOW (BE-16)
  tiktok.py, tiktok_api.py  # TikTok connect (BE-08): for now a labelled DEMO stand-in (GLOW_TIKTOK_DEMO), no OAuth yet
  assign.py         # staff share-out, no HTTP: each ok edit to the active staff member with the fewest open clips
                    # (BEGIN IMMEDIATE); activate / deactivate; reviews (BE-15)
  staff_api.py      # /api/staff/clips (my queue, approve / reject) and /api/staff/workload; staff only (BE-15)
tests/              # pytest, run in Docker; sync_cases.py / look_cases.py build the hard cases
docs/               # onboarding.md (start here), sent-yamnet.md (adding a model to SENT), tiktok-app-setup.md,
                    # planning/user-stories-plan.md (stories + tickets of the platform, section 12)
                    # demo-runbook.md (the stage demo step by step: what to click, the backup for each step)
                    # timings.md (the chain against the 2-minute target, per machine; BE-29)
scripts/
  use_synthetic_footage.py  # copies the synthetic concert into footage/ until we film our own
  make_echo_mock.py         # writes the SIMULATED data/echo_mock.csv (invented effects, documented at its top)
  deploy.sh                 # on the server: lock, note the commit, fetch + check out, build, up -d, /health, smoke test
  deploy_ssh.sh             # optional SSH forced command for a locked-down deploy key (docs/deploy.md §6); CD does not use it
  make_backups.py           # renders + checks a backup of every demo step into demo/, with backups.json (BE-28)
  timings.py                # every clip through the whole chain, step by step, cold and warm reference cache, with the
                            # machine and its load; table vs 120 s (docs/timings.md; tests/test_timings.py)
web/                # upload page + live agent view
footage/
  official/         # stage_cam.mp4, high_cam.mp4 (drone stand-in), reference audio
  fans/             # fan_01.mp4 ... (some filmed by friends together, many of the same chorus for CHOIR)
  metadata.json     # festival, place, set times, songs, camera start times and roles (close / wide / crowd)
  ground_truth.json # true answers (test footage only), for checks; agents never read it: phone offsets, SENT
                    # events, beats + drops, blocked views + shake
style/
  beachplease_style.md   # editing rules learned from official Beach, Please! clips
data/
  echo_mock.csv     # simulated performance data for ECHO
demo/
  fan_01.edl.json   # hand-written EDL of the demo edit
  backup_render.mp4 # pre-rendered backup in case live demo fails
  backup_crew.mp4, backup_choir.mp4, backups.json, replay/  # the other backups, manifest, studio JSON (git-ignored)
```

Reference audio: there is no mixing-desk recording. SYNC aligns every clip to the sound of an official camera (`reference_audio` in `footage/metadata.json`), and the method also works phone to phone (CREW, CHOIR). On the platform, a staff member uploads one long reference recording per event; `footage/metadata.json` describes the synthetic test event (section 12).

Demo footage will be simulated (Higgsfield) and labelled as simulated:
- Higgsfield makes the picture only.
- Every phone's and camera's sound is generated by us from one master track, the way `web/tools/footage/audio.py` does it (master + crowd + phone mic + the fan's own voice), and muxed onto the generated video. Clips generated with their own separate audio could never be synced.
- No generated footage of real people (section 4).

`footage/` is test material we film ourselves (a mini-event with a fixed "stage cam", a high "drone" angle and 6–10 phones in the crowd, 60 fps, real reactions, consent from people filmed). Do not commit large video files; use `.gitignore` and keep them local.

## 9. Build order (milestones)

1. Repo skeleton, EDL schema + validator, ffmpeg renderer that renders a hand-written EDL. *(Done 2026-12-08: Docker, `glow/edl.py`, `glow/render.py`, `glow/verify.py`, 31 tests. Verified on Linux; not yet on a Mac.)*
2. **SYNC** on our footage (fan clip ↔ official audio), with a debug plot of the alignment. *(Done 2026-12-08: `python -m glow.agents.sync <clip>` writes `sync.json` + `sync.png`; `scripts/sync_demo_edl.py` renders the demo edit with SYNC's offset. Verified on the synthetic footage only.)*
3. **SENT**: emotion timeline + peaks + audio mix plan. *(Done 2026-12-08: `python -m glow.agents.sent <clip>` / `--eval`; `scripts/sent_demo_edl.py` runs SYNC → SENT → mix plan → render → verify. Verified on the synthetic footage only.)*
4. **POW** with the style rules; first full auto-edit of one fan clip. *(Done 2026-12-09: `python -m glow.run <clip>` makes the whole edit by rules and checks it; all 6 test phones pass every check. Clip length comes from the content, up to 3 minutes. Verified on the synthetic footage only.)*
5. **HOOK**. *(Done 2026-12-09: the strongest moment opens every clip within 0.07 s, with a Romanian "POV: …" caption; `python -m glow.run` includes it. Verified on the synthetic footage only.)*
6. **GLOW** LLM planning step producing the EDL from agent outputs.
7. **CREW**, then **DIRECTOR**, then **CHOIR**.
8. Web UI: upload → live agent progress → before/after.
9. **ECHO** (simulated) + dashboard.
10. Demo hardening: backup render, timings, fallback paths.

## 10. Demo script (what must work on stage)

0. A staff account has already uploaded the event's reference recording (no fan upload works without one, section 12).
1. Upload a shaky raw fan clip in the GLOW web app.
2. The UI shows GLOW dispatching SYNC → SENT → POW → HOOK, each with a one-line result ("SYNC: FE!N, chorus, 01:02:14", "SENT: 3 scream peaks").
3. In under 2 minutes: before/after side by side.
4. CHOIR clip made from all the phones at the same chorus.
5. ECHO panel (simulated) showing which edit styles "perform".
6. A pre-rendered backup exists for every step.

## 11. How to work in this repo

- **Nothing is "done" until it is verified.** Never say a step, agent, fix or feature is done or works until you have run it and checked that it does exactly what it should:
  - run it end-to-end on the footage;
  - open the JSON it wrote and check that the values make sense, against the ground truth where we have one;
  - watch and listen to every video it renders;
  - check UI changes in a real browser.
  
  Decide before building how the step will be checked, and report what was checked and how. If something could not be verified, say exactly what and why; never present it as working.
- Work in small, testable steps; after each milestone, run it end-to-end on the real footage.
- Prefer simple, deterministic signal processing first; add ML/LLM only where it clearly improves the result.
- Every agent writes a JSON result to `runs/<run_id>/<agent>.json` so the UI and the LLM can read it and we can debug.
- Write short docstrings; keep code readable for a live code walkthrough with the jury.
- If something in this file conflicts with a new instruction from the team, ask before changing the product principles in section 4.

## 12. The platform (team decisions, 2026-12-12)

The agents run inside GLOW's own platform. The team decided how it works on 2026-12-12. The build plan, with stories and
tickets, is `docs/planning/user-stories-plan.md`. The product principles in section 4 still apply to everything below.

- **Accounts.** Fans create an account and sign in with their email and a password (no SMS). Forgotten passwords are reset through a link sent by email. The team creates staff accounts.
- **Terms.** At sign-up, and again when the terms change, every fan accepts GLOW's terms. They say the festival may use any video made by GLOW, so there is no per-clip opt-in.
- **Reference recordings.**
  - For every event (festival, stage, night), a staff member uploads one long reference recording (video or audio).
  - Fans cannot upload clips for an event until its reference is ready.
  - A video reference is also the event's stage camera (role `close`).
- **Analysis cache.** Each part of a reference is analysed once, whoever's clip needs it: the SYNC fingerprint of the whole recording, plus per 30-second chunk the decoded sound and the music map (beats, drops). The cache key includes the file's hash and the analysis version.
- **Posting.** GLOW never posts. The fan posts the clip themselves and links the TikTok post in GLOW.
- **Stats.**
  - GLOW follows the views, likes, comments and shares of linked posts.
  - It also follows festival TikToks the fan posted without GLOW. Those are for analysis only and never count for perks.
  - Real numbers need the fan to connect TikTok (`docs/tiktok-app-setup.md`). Until then, stats are simulated and labelled.
  - Completion rate is never shown.
- **Perks.**
  - Perks unlock only on rules GLOW can trust: first linked post, staff pick, crew edit, nights at the festival. View-based perks need verified TikTok stats.
  - Digital perks (badge, priority edit lane) are applied by GLOW. Festival perks are codes that staff redeem once.
  - No alcohol, age-restricted areas or cash.
- **Staff.** Every finished, checked GLOW edit is assigned automatically to one staff member, so everyone gets an equal share. Staff approve or reject clips for reposting. Staff also upload references, see which edit types perform (ECHO) and redeem perk codes.
- **Data.** Uploads, edits, references and stats are kept indefinitely. The legal risks (GDPR retention, minors) are listed in the plan, risks R1–R2.
