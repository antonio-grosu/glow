# GLOW · user stories → build plan (Planka)

Status: **approved** (2026-12-12), then **updated the same day with the team's answers** to the open questions (see
[Team decisions](#team-decisions-2026-12-12)). The Planka cards were created from the approved version; the cards that
these decisions change are listed in section 6.
Source of truth: `CLAUDE.md` and the code on branch `docs-enhance-user-stories` (same as `main` at `8b443f2`).

How to read this file:

1. [System map](#1-system-map): what the code is today
2. [Gap analysis](#2-gap-analysis-per-story): what each story already has and what is missing
3. [Enhanced user stories](#3-enhanced-user-stories) US-01 … US-28
4. [Backend tickets](#4-backend-tickets) BE-01 … BE-31, API contract first
5. [Frontend tickets](#5-frontend-tickets) FE-01 … FE-27
6. [Assignments and Planka placement](#6-assignments-and-planka-placement)
7. [Assumptions, open questions and risks](#7-assumptions-open-questions-and-risks)

The team's original stories (Romanian, kept word for word):

> **Scop festivalier:**
> 1. User da upload la video alaturi de timestamp(optional) si festivalul de unde este video si este returnat editat
> 2. Asignezi link de tiktok cu clipul editat + urmarire statistici + primesc perks
> 3. Faci grup cu prietenii si se da drop la video uri - iese produs combinat
>
> **Scop angajat:**
> 4. Vreau sa vad ce tipuri de edit functioneaza
> 5. Vreau sa vad clipurile editate automat asignate mie

How they map to the stories below:

| Team story | Enhanced stories |
| --- | --- |
| (none: needed by every "my", "friends" and "employee" story) | **US-01** Sign in as a fan or as festival staff (*enabler*) |
| 1. Upload with time + festival, get it back edited | **US-02** Upload with festival and optional time · **US-03** My edited clips are kept and downloadable |
| 2. TikTok link + stats + perks | **US-04** Link my TikTok post · **US-05** Track my post's stats · **US-06** Connect my TikTok account for real stats · **US-07** Unlock perks |
| 3. Friends group → combined clip | **US-08** Create a crew · **US-09** Drop our videos into the crew · **US-10** Get one combined crew clip |
| 4. Which edit types work | **US-11** See which edit types perform |
| 5. Auto-edited clips assigned to me | **US-12** Review the auto-edited clips assigned to me |
| 6. *(added by the team on 2026-12-12)* The stats agents also follow videos not posted with GLOW | **US-13** Follow the stats of festival videos posted without GLOW |
| 7. *(team answers, 2026-12-12)* Staff upload a long reference recording; no upload without one; analyse each part of a reference once | **US-14** Upload an event's reference recording *(staff)* · **US-15** Analyse each part of a reference only once (cache) |
| 8. *(team answers, 2026-12-12)* Perks thought through; terms that let the festival use every GLOW video | **US-16** Redeem perk codes at the festival *(staff)* · **US-17** Accept the terms at sign-up |
| 9. *(team decision, 2026-12-12)* Email and password instead of SMS | **US-01** rewritten · **US-18** Reset a forgotten password *(follows from it)* |
| 10. *(team request, 2026-12-12)* Gamified perks with a mascot | **US-19** Play along with Licu, GLOW's mascot · FE-07 rewritten as a constellation |
| 11. *(added 2026-12-12)* CHOIR, step 4 of the stage demo (CLAUDE.md §10), left out of the first plan | **US-20** One CHOIR clip from many phones at the same chorus |
| 12. *(added 2026-12-12)* GLOW's LLM planning step (CLAUDE.md §5, milestone 6), left out of the first plan | **US-21** GLOW plans the edit with an LLM, inside the rules |
| 13. *(added 2026-12-13)* The remaining milestones 7, 9 and 10 (CLAUDE.md §9) | **US-22** CHOIR in the app · **US-23** DIRECTOR highlights · **US-24** ECHO applies edit settings · **US-25** Backups and timings for the demo |
| 14. *(added 2026-12-13)* CI/CD: no workflows existed, deploys were manual | **US-26** Every change tested before it merges, one-click deploy with a smoke test |
| 15. *(team request, 2026-12-13)* The UI should look professional, not generated | **US-27** Design system and the fan's demo path · **US-28** The staff screens on the same design system |

Stories were split wherever a team story was over 8 points (INVEST). US-01 is the only story the team did not write. It is
a technical enabler (accounts and roles) that five of the team's stories need, and it is marked as such.

> **Timing.** The hackathon is today and tomorrow (12–13 Dec 2026, 24 h). The whole plan is 173 ticket points; the
> **Must** stories are 66. Section 6 proposes the cut line. Every milestone of CLAUDE.md §9 now has cards: CHOIR (US-20,
> US-22), the LLM planning step (US-21), DIRECTOR (US-23), ECHO's learning (US-24) and the demo hardening (US-25).

### Team decisions (2026-12-12)

The team answered the open questions. Every story and ticket below already follows these decisions.

| # | Question | Decision | What changed in this plan |
| --- | --- | --- | --- |
| Q1 | Real SMS or demo codes? | **Real sign-in with email and password** (first answered "real SMS", then changed to email and password the same day). | US-01 / BE-02 / FE-01 rewritten for email and password. New US-18: reset a forgotten password by email. |
| Q5 | TikTok developer app? | **None yet; the team has a domain.** | New guide: [`docs/tiktok-app-setup.md`](../tiktok-app-setup.md). US-06 stays Could, and can run in TikTok's sandbox with up to 10 team accounts. |
| Q8 | What are the perks? | **GLOW proposes them.** | US-07 rewritten with a perk catalogue: perks GLOW grants by itself and perks the festival gives at the venue. New US-16: staff redeem perk codes. |
| Q10 | Which clips are "assigned to me", and consent? | **Every clip made by GLOW. The terms say any GLOW video may be used. Each employee gets an equal share.** | US-12 rewritten: no per-clip opt-in; every finished GLOW edit is assigned automatically and evenly to a staff member. New US-17: fans accept the terms at sign-up. |
| Q15 | Posts made without GLOW | **Never count for perks; analysis only.** | US-13: no fan-side comparison; the staff comparison stays. |
| Q6 | A "post" button? | **No. The fan posts and then links the post.** | US-04 / FE-04: the fake "Postează pe Instagram" button is replaced by "Leagă postarea TikTok"; GLOW never posts and never opens TikTok for the fan. |
| Q7 | Completion rate | **Hide it.** | Removed from every screen and contract, including the simulated ECHO data. |
| Q3 | Where does the reference audio come from? | **A staff member uploads a long reference recording per event. Without one, no upload is possible. Two fans using the same part of a reference must not cause the same analysis twice.** | New US-14 (staff upload a reference), new US-15 (analysis cache). US-02 and US-09 refuse uploads for events without a reference. |
| Q12 | How long do we keep data? | **Indefinitely.** | No retention or deletion jobs (BE-07 no longer deletes old stats). See risk R1 in section 7. |


---

## 1. System map

### Stack

| Layer | What | Where |
| --- | --- | --- |
| Backend | Python 3.12, FastAPI, uvicorn, numpy/scipy/librosa, Pillow, matplotlib, ffmpeg 7 (all in Docker) | `Dockerfile`, `docker-compose.yml`, `requirements.txt` (pinned; `anthropic` is pinned but unused so far) |
| Frontend | React 19, TypeScript 7, Vite 8, Three.js, GSAP; no UI or chart library | `web/package.json`, `web/vite.config.ts` (proxies `/api` and `/health` to `127.0.0.1:8000`) |
| Media | ffmpeg filtergraphs, EDL JSON → mp4 | `glow/render.py`, `glow/edl.py`, `glow/verify.py` |
| Hosting | Same Docker image on the laptops and (by the end of the hackathon) on a server; API bound to `127.0.0.1:8000` | `docker-compose.yml` |

### Backend modules

| Module | Role |
| --- | --- |
| `glow/api.py` | FastAPI app. Upload, a live SSE event stream, result files, `/health`. **Runs are kept in a Python dict** (lost on restart) and processed one at a time by a single-thread `ThreadPoolExecutor`. Files land in `runs/web/<run_id>/`. |
| `glow/orchestrator.py` | `run(clip, run_dir, on_step)`: constant fps → SYNC → SENT → POW → HOOK → EDL validate → render → verify; writes `glow.json`. |
| `glow/agents/sync.py`, `sent.py`, `pow.py`, `hook.py` | Implemented and verified on synthetic footage. SYNC, POW and HOOK take a `metadata_path` (default `footage/metadata.json`). |
| `glow/agents/crew.py`, `choir.py`, `director.py`, `echo.py` | **Stubs** (`raise NotImplementedError`). |
| `glow/edl.py` | EDL v1 (Pydantic) + `validate()` + `compute_metrics()`. Already allows several `fan` sources with one `audio.source` (useful for CREW). |
| `glow/music.py`, `glow/look.py` | Beats and drops; is the fan's picture usable (shake, blocked, dark). |
| `glow/media.py`, `overlays.py`, `fonts.py`, `doctor.py`, `run.py` | ffmpeg helpers, caption PNGs, fonts, environment check, CLI. |

### Data model

**There is no database and there are no migrations.** All state is files:

- `footage/metadata.json`: **one** event (synthetic "Beach, Please! 2026 test mini-event": a set, cameras, a reference audio).
- `runs/web/<run_id>/`: the upload plus every agent's JSON (`sync.json`, `sent.json`, `pow.json`, `hook.json`, `edit.edl.json`, `glow.json`) and `final.mp4`.
- `data/echo_mock.csv`: header only (`clip_id,cut_len_s,official_ratio,hook_type,views,completion_rate,shares,simulated`), no rows.

### API today (`glow/api.py`)

| Method · path | Request | Response | Errors |
| --- | --- | --- | --- |
| `GET /health` | – | doctor checks as JSON | – |
| `POST /api/runs?name=<file>` | raw video bytes | `201 {"id"}` | 400 wrong type / empty / unreadable / no audio or video; 413 > 1 GB |
| `GET /api/runs/{id}/events` | – | SSE: `{"step","state":"started"\|"done","line"}`, then `finished {ok, problems, failed_checks, seconds}` or `failed {error}`; `heartbeat` every 2 s | 404 unknown run |
| `GET /api/runs/{id}/files/{name}` | – | `final.mp4`, `sync.json`, `sent.json`, `hook.json`, `edit.edl.json`, `glow.json` | 404 |

Errors are FastAPI's `{"detail": "<plain-language message>"}`; `web/src/shared/backend.ts` already shows `detail` to the user.
**Auth: none.** Every endpoint is open to anyone who can reach the server.

### Frontend (`web/src`)

- Routes (hash router, `web/src/shared/router.ts`): `#/login`, `#/clips`, `#/upload`, `#/studio/<clipId>`, `#/result/<clipId>`.
- Screens: `web/src/e/screens/Login.tsx` (cosmetic phone + SMS code: the code types itself as "2027"), `Clips.tsx`
  (hard-coded `CLIPS`, simulated views), `Upload.tsx` (drag and drop, phone gallery, hard-coded "detected" festival/time),
  `Studio.tsx` + `e/core/CoreStudio.tsx` (live agents), `Result.tsx` (before/after, fake "Post on Instagram", "Save" does nothing).
- State: `web/src/shared/store.ts`, a tiny `useSyncExternalStore` store (`signedIn`, `festival`, `selected`, `localFile`, `localName`) mirrored to `sessionStorage`.
- Shared types and data: `web/src/shared/data.ts` (`AGENTS`, `FESTIVALS` with ids `beachplease`, `galaxia`, `nebulax`, …, `CLIPS`, `USER`, `SET`), `media.ts` (`SentData`, `Edl`), `pipeline.ts` (`SyncInfo`, `HookInfo`, `RunInput`, studio script), `backend.ts` (upload, SSE follow with heartbeat watchdog, result mapping, **simulated fallback when the backend is unreachable**).
- 3D: `web/src/e/universe.ts` (festival planets, camera shots per screen), `web/src/e/core/world.ts` (the GLOW core).

### Tests

- Backend: pytest in Docker, about 190 tests (`tests/`), slow ones behind `-m slow`. `tests/test_api.py` covers `/health` only.
- Frontend: **no test runner** (no `test` script in `web/package.json`). Layout checks: `web/tools/shoot.py`; final checks in real Chrome (`web/README.md`).

---

## 2. Gap analysis per story

Legend: ✅ exists · 🟡 partly built · ❌ missing.

### US-01 Sign in as fan or staff (enabler)

| | Backend | Frontend |
| --- | --- | --- |
| ✅ | – | Login screen with phone → code steps and festival planet picker (`web/src/e/screens/Login.tsx`); avatar "Ieși" (sign out) button (`web/src/e/App.tsx:106`) |
| 🟡 | – | `signedIn` is a `sessionStorage` flag (`web/src/shared/store.ts`); the code auto-types "2027" (`Login.tsx:28`); Apple/Google buttons only fill in a fake number |
| ❌ | Database, users with email and password, sessions, roles (fan/staff), password reset, auth on every endpoint (`glow/api.py`) | `GET /api/me` on load, email/password forms, sign-out call, role-based routing, a test runner |

### US-02 Upload with festival and optional time

| | Backend | Frontend |
| --- | --- | --- |
| ✅ | `POST /api/runs` with type, size and picture+sound checks (`glow/api.py:58-98`); queue + SSE; full agent chain (`glow/orchestrator.py`); agents accept `metadata_path` (`glow/agents/sync.py:337`, `pow.py:416`, `hook.py:241`) | Upload screen with drag and drop and gallery (`Upload.tsx`); live studio (`Studio.tsx`, `backend.ts` `useGlowRun`); before/after (`Result.tsx`); simulated fallback |
| 🟡 | One event only (`footage/metadata.json`); the logo's festival is guessed from the event name (`glow/agents/pow.py:293`) | Festival is just the skin switch (`App.tsx` `SkinSwitch`) and is never sent; "DETECTAT …" and "Filmat 10 iulie 2027 · 00:41" are hard-coded (`Upload.tsx:61-77`, `data.ts:84` `SET`); a local file reuses `fan_01` as its id (`Upload.tsx:31`); `accept="video/*"` (`Upload.tsx:85`) while the server takes only mp4/mov/m4v |
| ❌ | `festival` and `recorded_at` parameters; an event catalogue (several festivals/nights/stages); picking the event from festival + time; reading the file's own `creation_time` | Festival picker, optional time field, showing the event the server resolved |

### US-03 My edited clips are kept and downloadable

| | Backend | Frontend |
| --- | --- | --- |
| ✅ | Every run's files on disk in `runs/web/<id>/`; `GET /api/runs/{id}/files/{name}` | Clips screen with status badges, filters and cards (`Clips.tsx`); Result screen |
| 🟡 | Runs live in an in-memory dict (`api.py` `runs`): a restart forgets them | Clips list is the hard-coded `CLIPS` (`data.ts:72`); "Salvează" does nothing (`Result.tsx:60`) |
| ❌ | Clips owned by a user, list/detail endpoints, download with a proper filename, poster image, recovery after restart | Real list, failed state, download, empty state |

### US-04 Link my TikTok post

| | Backend | Frontend |
| --- | --- | --- |
| ✅ | – | – |
| 🟡 | – | "Postează pe Instagram" only flips a local flag (`Result.tsx:57`) |
| ❌ | Everything: post links, URL validation, oEmbed check | Everything |

### US-05 Track my post's stats

| | Backend | Frontend |
| --- | --- | --- |
| ✅ | – | Simulated numbers are already labelled "simulat" (`data.ts` `Clip.views/completion/shares`, `Clips.tsx:31-35`, `Result.tsx:50-56`); `fmtViews` (`web/src/shared/format.ts`) |
| ❌ | Stats storage, providers, refresh job, endpoints | Real stats panel, totals, refresh |

### US-06 Connect my TikTok account (real stats)

| | Backend | Frontend |
| --- | --- | --- |
| ✅ | `.env` is already git-ignored (for secrets) | – |
| ❌ | TikTok developer app, OAuth (Login Kit), token storage, Display API calls | Connect / reconnect / disconnect |

### US-07 Unlock perks

Nothing exists in the backend or the frontend.

### US-08 Create a crew · US-09 Drop our videos · US-10 Combined crew clip

| | Backend | Frontend |
| --- | --- | --- |
| ✅ | SYNC per clip, and per CLAUDE.md the method also works phone to phone; upload checks reusable (`api.py` `save_upload`, `check_video`); EDL v1 allows several `fan` sources with one soundtrack (`glow/edl.py:52-59`, validator `:234-304`); POW building blocks (`pow.py`, `music.py`, `look.py`); render + verify; **6 synthetic phones of the same moment** (test data) | CREW agent entry and colour (`data.ts` `AGENTS`); studio and result screens to reuse |
| 🟡 | `glow/agents/crew.py` is a stub | Studio pipeline is fixed to SYNC → SENT → POW → HOOK (`data.ts:37` `PIPELINE`) |
| ❌ | Groups, membership, invite codes, group clips, overlap timeline, CREW agent, crew runs | Crew screens: create/join, drop videos, timeline, "make our clip" |

### US-11 See which edit types perform

| | Backend | Frontend |
| --- | --- | --- |
| ✅ | Per run: EDL metrics (`compute_metrics`: `fan_pov_ratio`, `duration_s`, `cuts`), `hook.json` (moment kind, caption) | – |
| 🟡 | `glow/agents/echo.py` stub; `data/echo_mock.csv` header only | ECHO lines in `data.ts` are hard-coded strings ("Hook cu țipăt: +38% vizualizări (simulat)") |
| ❌ | Edit features per clip, a simulated dataset, aggregation endpoint, staff role | Staff dashboard |

### US-12 Review the auto-edited clips assigned to me

| | Backend | Frontend |
| --- | --- | --- |
| ✅ | Result files endpoint | Before/after player in `Result.tsx` (to extract and reuse) |
| ❌ | Staff role, automatic even assignment of GLOW clips to staff, review status, staff endpoints | Staff queue, review actions |

### US-13 Follow the stats of festival videos posted without GLOW

Nothing exists yet. It builds directly on US-04 and US-05: the same link checks, providers and refresh job, but a
followed post no longer needs a GLOW clip.

| | Backend | Frontend |
| --- | --- | --- |
| ❌ | Posts without a clip, a per-post API, "with vs without GLOW" aggregates for staff | "Follow a TikTok" on My clips, the staff comparison card |

### US-14 Upload an event's reference recording · US-15 Analyse each part of a reference once

| | Backend | Frontend |
| --- | --- | --- |
| ✅ | SYNC already fingerprints a whole reference **once** and caches it on disk, keyed by the file (`glow/agents/sync.py:92`, `runs/cache/sync_ref_*.npy`). POW already copes with events that have only a stage camera: stage cutaways only if a `close` camera exists (`glow/agents/pow.py:153`), scale shots only for the roles present (`pow.py:178`). | – |
| 🟡 | Event knowledge is one hand-written file (`footage/metadata.json`). **The reference window is analysed again for every fan clip:** POW runs `music_map` (beats + drops) on the reference (`pow.py:437`) and SENT decodes the same reference window (`glow/agents/sent.py:264`) | – |
| ❌ | Events stored in the database, staff upload of long recordings, ingest job, refusing uploads without a reference, a cache for per-part analyses | Staff screen to create events and upload references |

### US-19 Play along with Licu (gamified perks)

Nothing exists yet. The web app already has GSAP (`web/package.json`) for the animations, and a universe of planets and
stars (`web/src/e/universe.ts`) that the constellation and Licu can match.

### US-16 Redeem perk codes · US-17 Accept the terms

Nothing exists in the backend or the frontend. The current login (`web/src/e/screens/Login.tsx`) has no terms step.

---

## 3. Enhanced user stories

Conventions for every story:

- **Estimate** uses the 1-2-3-5-8 scale. It is the sum of the story's ticket points, rounded up to the scale (the sum is shown in brackets).
- UI copy in quotes is Romanian, as in the app; the team may reword it.
- "Simulated" follows CLAUDE.md principle 5: anything not real is labelled "simulat" in the UI.
- `A<n>` is an assumption and `Q<n>` an open question, both in section 7.

### US-01 · Sign up and sign in with email and password *(enabler, not in the team's list)*

**Why it exists:** the team's stories say "my clips", "friends", "assigned to me" and "employee", and all of those need
accounts and roles. The login screen already exists, but it is cosmetic.

**Team decision (2026-12-12):** email and password. This replaces the SMS codes decided earlier the same day.

**Story:** As a **fan**, I want to create an account with my email and a password and sign in with them, so that my
clips, links, perks and crews are mine on any device. As a **festival staff member**, I want to sign in to a staff
account, so that I get the staff tools and fans do not.

**Priority:** Must · **Estimate:** 8 (8) · **Tickets:** BE-01, BE-02, FE-01

**Acceptance criteria**

1. **Given** I am new, **when** I enter my email, a password and optionally a display name, accept the terms (US-17) and tap "Creează cont", **then** my account is created, I am signed in, and I land on "Clipurile mele".
2. **Given** I have an account, **when** I enter my email and password and tap "Intră", **then** I am signed in and stay signed in after reloading the page (session of 30 days).
3. **Given** a wrong email or a wrong password, **then** I see "Email sau parolă greșită". The message is the same for both, so nobody can learn which emails have accounts.
4. **Given** 5 failed attempts for one email within 15 minutes, **then** further attempts for that email must wait: "Prea multe încercări · încearcă peste N min" (HTTP 429).
5. **Given** I sign up with an email that already has an account, **then** I see "Există deja un cont cu acest email" and a link to sign in (HTTP 409).
6. **Given** a weak password (fewer than 8 characters, or one of the most common passwords), **then** I see what is wrong, and no account is created.
7. **Given** I am signed in, **when** I tap the avatar and "Ieși", **then** my session is revoked on the server and I am back on the login screen. The browser's back button does not show my clips.
8. **Given** a staff account created by the team, **when** that person signs in the same way, **then** they land in the staff area. A fan never sees staff screens: the UI redirects and the API answers 403.
9. **Given** the backend cannot be reached (the offline laptop fallback of CLAUDE.md §7), **then** the login keeps today's demo behaviour, labelled "mod demo · simulat", and nothing pretends to be a real account.
10. **Given** I forgot my password, **when** I tap "Am uitat parola", **then** I go to the password reset (US-18).

**Edge cases and validation**

- Emails are trimmed and compared case-insensitively. Only the format is checked; there is no confirmation email in v1 (Q16).
- Passwords are 8–128 characters. Any character is allowed, including spaces, and they are never trimmed.
- A session that expires mid-use: the next API call returns 401 and the app goes to login, then returns to the same route after sign-in.
- Two tabs: signing out in one makes the other go to login on its next API call.
- Staff accounts cannot be self-registered. The team creates them with a CLI command and an email.

**Non-functional**

- Security:
  - passwords are hashed with scrypt (Python's `hashlib.scrypt`, no new dependency) with a per-user salt;
  - session tokens are stored hashed;
  - the session cookie is `HttpOnly`, `SameSite=Lax`, and `Secure` on the server (HTTPS);
  - logins are rate-limited per email and per IP.
- Privacy: emails are never logged in full (masked as `a•••@gmail.com`) and never shown to other users. Minors (14–18) use the app (CLAUDE.md §4), so we store no birth date and no name unless the fan types a display name.
- Accessibility: the right `autocomplete` values (`email`, `current-password`, `new-password`) so password managers work, and a show/hide password toggle.

**Out of scope:** Apple/Google sign-in (the buttons get "în curând", Q16), confirming the email at sign-up (Q16),
changing the email, two-factor authentication, account deletion UI (data is kept indefinitely, Q12 and risk R1).

**Dependencies:** none, so this goes first. The password reset (US-18) needs an email provider (Q16).

---

### US-02 · Upload a video with its festival and an optional time, get it back edited

**Team's words:** *"User da upload la video alaturi de timestamp(optional) si festivalul de unde este video si este returnat editat"*

**Story:** As a **fan**, I want to upload a video together with the festival it is from and, optionally, when I filmed it,
so that GLOW finds the right concert moment and gives me back a festival-style edit.

**Priority:** Must · **Estimate:** 8 (6) · **Tickets:** BE-03, FE-02

**Acceptance criteria**

1. **Given** I am on "Clip nou", **when** I drop or pick an `.mp4`, `.mov` or `.m4v` video, **then** I see its preview, a festival picker preset to my current festival, and an optional "Când ai filmat?" date and time field. For a local file the field is prefilled from the file's date and marked "din fișier"; I can change or clear it.
2. **Given** a festival is chosen (time optional), **when** I tap "GLOW it", **then** the upload starts with progress and the studio shows SYNC → SENT → POW → HOOK live. For a 30–60 s clip the before/after appears within 2 minutes (CLAUDE.md §7 target).
3. **Given** I gave a time, or the video file carries its own recording time, **when** that time falls inside one of the festival's events (a night on a stage) **that has a reference recording** (US-14), **then** the studio names it (e.g. "Beach, Please! · Main Stage · Noaptea 4") and SYNC searches only that event's reference.
4. **Given** there is no time and the festival has several events with a reference, **when** I upload, **then** GLOW tries those events one by one (at most 8) and uses the first where SYNC is `ok`.
5. **Given** the clip is not found in the reference (SYNC `unsure` or `not_found`), **then** I still get an edit made only from my own footage, and the result says so ("Momentul din concert nu e sigur · fără camere oficiale", existing behaviour).
6. **Given** the festival, or the night and stage at my time, has **no reference recording yet** (team decision Q3), **then** nothing is uploaded and I see "Nu avem încă înregistrarea oficială pentru acest moment · încearcă mai târziu". The picker shows such festivals as "în curând".
7. **Given** something is wrong before upload, **then** I see a message and nothing is sent:
   - no festival chosen: the button is disabled with a hint;
   - wrong file type: "GLOW ia .mp4, .mov, .m4v";
   - over 1 GB: "Clipul e mai mare de 1 GB";
   - time in the future or before 2020: a field error.
8. **Given** the server rejects the file (unreadable, or no sound), **then** the server's plain message is shown on the upload screen and I can pick another file.
9. **Given** the backend cannot be reached, **then** the simulated run plays, labelled "simulat · backend indisponibil" (existing behaviour).
10. **Given** the run fails (an agent error, or the checks fail), **then** the studio shows the plain reason and "Încearcă din nou" (existing `onRetry`).

**Edge cases and validation**

- The upload breaks mid-way: show an error with a retry. The server already deletes a half-written run (`api.py` `create_run`).
- Double tap on "GLOW it" creates one run (the button is disabled while uploading).
- Time zone: the field is Romanian local time (Europe/Bucharest) and is sent as ISO 8601 with its offset.
- The picker lists only festivals with at least one event that has a ready reference (from `GET /api/festivals`). Others appear disabled, marked "în curând". The server checks again on upload, because a reference can still be processing.
- The festival chosen does not match the time (e.g. a NIBIRU festival with a Beach, Please! date): no event with a reference matches, so criterion 6 applies.

**Non-functional**

- Performance: resolving the event adds no noticeable time. Trying several events costs about 3 s each (SYNC caches the reference fingerprints). Parts of a reference that another fan's clip already used are not analysed again (US-15).
- Privacy: phone videos can carry GPS tags in their metadata. GLOW reads only `creation_time` and never stores or uses location.
- Logging: festival, event id, where the time came from (`fan` / `file` / none) and the SYNC status go into `glow.json`, for debugging and for ECHO.

**Out of scope:** detecting the festival from GPS, trimming before upload, several clips in one upload (the crew flow, US-09), blurring strangers' faces (the toggle stays "în curând").

**Dependencies:** US-14 (events and their reference recordings live in the database; until BE-17 lands, BE-03 can read
the synthetic event from `footage/metadata.json`). Once US-01 ships, BE-04 makes upload require sign-in.

---

### US-03 · My edited clips are kept, listed and downloadable

**Team's words:** *"… si este returnat editat"* (and the edit stays mine)

**Story:** As a **fan**, I want my edited clips kept in "Clipurile mele" and downloadable, so that I can come back later and
post them wherever I want.

**Priority:** Must · **Estimate:** 8 (8) · **Tickets:** BE-04, BE-05, FE-03

**Acceptance criteria**

1. **Given** I have uploaded clips, **when** I open "Clipurile mele", **then** I see them newest first, each with a poster, festival, time, duration and status: "În lucru", "Gata" or "Eșuat".
2. **Given** a clip is still being edited, **when** I open it, **then** I rejoin the live studio at the step it has reached (the event stream replays every earlier step).
3. **Given** a finished clip, **when** I open it, **then** I see before/after, and "Salvează" downloads the edit as `GLOW_<festival>_<date>_<time>.mp4`.
4. **Given** I sign in with the same number on another device, **then** I see the same clips.
5. **Given** the server restarted while my clip was queued or being edited, **then** it is processed again automatically, without a new upload.
6. **Empty:** with no clips I see "Niciun clip încă" and a "Clip nou" button.
7. **Failed:** a failed clip shows its plain reason and "Încearcă din nou", which re-runs the same upload.
8. **Given** the URL holds another user's clip id, **then** I see "Clipul nu există". The API answers 404 and never confirms that the clip exists.
9. **Given** the backend cannot be reached, **then** the placeholder clips are shown, labelled "simulat" (existing fallback).

**Edge cases and validation**

- More than 50 clips: "Mai multe" loads the next page.
- While any clip is in progress, the list refreshes every 5 s.
- iOS Safari opens the video instead of saving it; show a hint: "ține apăsat ca să salvezi".
- At most 3 of my clips can be queued at once (protects the single editing worker during the demo). A fourth upload gets "Ai deja 3 clipuri în lucru" (A4).

**Non-functional**

- Security: files are served only to their owner (and, in US-12, to assigned staff when the fan shares the clip).
- Video endpoints support HTTP range requests, so players can seek.
- Storage: uploads and edits are kept indefinitely (team decision Q12), so `runs/web/` only grows: watch the server's disk (risk R1).

**Out of scope:** deleting clips (data is kept indefinitely, Q12), editing an edit by hand, posting to platforms from GLOW (Q6).

**Dependencies:** US-01 (owner), US-02 (new upload parameters).

---

### US-04 · Link the TikTok post I made with my GLOW clip

**Team's words:** *"Asignezi link de tiktok cu clipul editat"*

**Story:** As a **fan**, I want to attach the link of the TikTok post I made with my GLOW clip, so that GLOW can follow how
it performs and the festival can see the reach its fans build.

**Priority:** Should · **Estimate:** 5 (5) · **Tickets:** BE-06, FE-04

**Acceptance criteria**

1. **Given** a finished clip, **when** I open it, **then** I see "Salvează" (download) and a "Leagă postarea TikTok" field: "Ai postat clipul? Lipește linkul". There is no post button: I post the clip myself, then link it (team decision Q6).
2. **Given** I paste a TikTok video link (full `tiktok.com/@user/video/<id>` or short `vm.` / `vt.tiktok.com`), **when** I tap "Leagă", **then** GLOW checks that the video exists and is public, and shows a card: thumbnail, @author, caption and "Deschide pe TikTok".
3. **Given** the text is not a TikTok video link, **then** I see "Nu e un link de video TikTok" and nothing is sent.
4. **Given** the video is private or deleted, **then** I see "TikTok nu găsește video-ul. E public?" and nothing is saved.
5. **Given** the same TikTok video is already linked to a clip, **then** I see "Video-ul e deja legat de un clip" (409).
6. **Given** TikTok does not answer within 5 s, **then** I see "TikTok nu răspunde, încearcă din nou" and nothing is saved.
7. **Given** a linked post, **when** I tap "Dezleagă" and confirm, **then** the card disappears and its stats stop updating.
8. **Given** a clip that is not finished, **then** linking is not offered.

**Edge cases and validation**

- Tracking parameters (`?is_from_webapp=1&sender_device=pc`) are stripped. A pasted share text with extra words has the URL extracted from it.
- One linked post per clip and platform. To change it, unlink and then link again.
- A link does not prove the fan owns the post. It is marked "neverificat" until US-06 confirms it.

**Non-functional**

- Security (SSRF): the server only fetches `tiktok.com` hosts, follows at most 3 redirects and times out after 5 s.
- Privacy: only public post metadata is stored.
- Analytics: link and unlink events are logged for ECHO.

**Out of scope:** posting from GLOW in any form, including TikTok's Content Posting API (team decision Q6); Instagram/YouTube links; proving ownership (US-06).

**Dependencies:** US-03. External: TikTok oEmbed (public, no key needed).

---

### US-05 · Track my linked post's stats

**Team's words:** *"+ urmarire statistici"*

**Story:** As a **fan**, I want to see the views, likes, comments and shares of my linked post over time, so that I know
what my clip achieved and the festival can measure the reach fans build.

**Priority:** Should · **Estimate:** 8 (6) · **Tickets:** BE-07, FE-05

**Acceptance criteria**

1. **Given** a linked post, **when** I open the clip, **then** I see the latest views, likes, comments and shares, "actualizat acum N min", and a small trend line.
2. **Given** the numbers come from the simulated provider (TikTok not connected, see US-06), **then** every number carries the "simulat" label.
3. **Given** my TikTok is connected and the post is verified (US-06), **then** the numbers are real and labelled "TikTok".
4. **Given** a post linked in the last 30 days, **then** its stats refresh every 15 minutes. "Reîmprospătează" refreshes immediately, at most once a minute per post; otherwise "Poți reîmprospăta peste N s".
5. **Given** I just linked a post, **then** the first snapshot is fetched right away.
6. **Given** I have linked posts, **then** the totals on "Clipurile mele" (views, shares, posted clips) come from them, labelled "simulat" when any number is simulated.
7. **Given** the provider fails, **then** the last known numbers stay, with "nu s-au putut actualiza · <time>".
8. **Empty:** with no linked post the stats panel is hidden, and the totals read 0 with "Leagă un TikTok ca să vezi statistici".

**Edge cases and validation**

- Numbers can go down (TikTok corrections) and are shown as they are.
- Large numbers use `fmtViews`.
- The post was deleted on TikTok: "Postarea nu mai există" and refreshing stops.

**Non-functional**

- Performance: the refresh job runs outside the editing worker and never delays edits. TikTok calls are batched, up to 20 videos per request.
- Data: stats history is kept indefinitely (team decision Q12).

**Out of scope:** completion rate and watch time (not in TikTok's public API, and hidden everywhere: team decision Q7), comment text, other platforms.

**Dependencies:** US-04. US-06 for real numbers.

---

### US-06 · Connect my TikTok account so the stats are real

**Team's words:** *"+ urmarire statistici"* (the real-data part)

**Story:** As a **fan**, I want to connect my TikTok account once, so that GLOW reads my posts' real numbers and can
confirm that the posts are mine.

**Priority:** Could · **Estimate:** 8 (6) · **Tickets:** BE-08, FE-06

**Why Could:** it needs a TikTok developer app with Login Kit and the Display API. The team has none yet (Q5) but has a
domain. [`docs/tiktok-app-setup.md`](../tiktok-app-setup.md) is the step-by-step guide. In TikTok's **sandbox** (no app
review) up to 10 TikTok accounts can connect, which is enough for the team's own demo; real fans need TikTok's app
review, for which TikTok states no review time. The simulated provider from US-05 covers the demo until then.

**Acceptance criteria**

1. **Given** I am signed in, **when** I tap "Conectează TikTok", **then** I see TikTok's consent screen (read my public videos only). After I accept, I am back in GLOW and see "TikTok conectat ca @handle".
2. **Given** I am connected, **then** my linked posts that are on my TikTok account become "verificat" and their stats switch from simulated to real.
3. **Given** a linked post that is not on my connected account, **then** it stays "neverificat" with the reason "nu e pe contul tău TikTok conectat".
4. **Given** I cancel on TikTok, **then** I return to GLOW with "Conectarea a fost anulată" and nothing is stored.
5. **Given** my token expired and cannot be refreshed, **then** I see "Reconectează TikTok" and the stats keep their last known values.
6. **Given** I tap "Deconectează TikTok", **then** the tokens are revoked and deleted, my posts return to "neverificat" and the stats return to simulated (or hidden).

**Edge cases and validation**

- The OAuth `state` does not match (CSRF): the callback is refused.
- The same TikTok account connected by a second GLOW user: 409 "Contul TikTok e deja conectat la alt număr".
- The fan unticks the video permission on TikTok's screen: treated as "not connected", with a message.

**Non-functional**

- Security: tokens are encrypted at rest with a server secret. Secrets live in the git-ignored env file and never appear in the repo or the logs.

**Out of scope:** posting through the TikTok API, other platforms.

**Dependencies:** US-05. External: the TikTok developer app from [`docs/tiktok-app-setup.md`](../tiktok-app-setup.md)
(sandbox with the team's accounts for the demo, app review for real fans) and the server's HTTPS domain (the team has one).

---

### US-07 · Unlock perks for posting my GLOW clips

**Team's words:** *"+ primesc perks"* · team decision Q8: GLOW proposes the perks.

**Story:** As a **fan**, I want to unlock perks when I post my GLOW clips, so that posting is worth it for me and the
festival gets more fan posts.

**Priority:** Could · **Estimate:** 8 (8) · **Tickets:** BE-09, FE-07

**Why Could:** perks push fans to post, but the demo works without them, and the festival perks need the festival's
approval and budget (Q8b).

**Gamified, with a mascot:** the perks screen is a constellation (FE-07), and Licu, GLOW's firefly mascot, adds levels,
quests, celebrations and share cards: see US-19.

**Perk catalogue (proposal)**

There are two kinds of perk:

- **Digital perks:** GLOW grants and applies them itself. They cost nothing and need no festival staff.
- **Festival perks:** a code the fan shows at the festival, which staff redeem once (US-16). They need the festival's approval.

A perk unlocks on a rule. Only rules GLOW can trust today give real perks:

| Rule | Meaning | Trusted today? |
| --- | --- | --- |
| `first_post` | the fan links their first post for that festival (US-04) | yes: the post exists and is public (oEmbed) |
| `staff_pick` | a staff member approves the clip for repost (US-12) | yes |
| `crew_edit` | the fan's crew makes a combined clip (US-10) | yes |
| `nights` | GLOW edits from N different nights of the festival | yes |
| `views_at_least` | a linked post reaches N views | only with verified TikTok stats (US-06). With simulated stats the perk is a labelled **DEMO** that cannot be redeemed. |

Posts made without GLOW never count (team decision Q15).

Until US-06 works, anyone could paste someone else's viral link. So real perks use only the first four rules.

**Digital perks GLOW can deliver by itself (v1 in bold)**

| Perk | Unlocked by | What the fan gets |
| --- | --- | --- |
| **"Creator Beach, Please! 2027" badge** | `first_post` | A badge on the profile and on the fan's clips |
| **Priority lane** | `first_post` | For the rest of that night, the fan's uploads jump the editing queue |
| **"Ales de festival"** | `staff_pick` | The clip is marked as picked, and the staff queue shows the fan's TikTok @handle so the repost credits them |
| Festival frame pack | `nights` = 3 | An extra branded intro card or frame for later edits. Visual only: the fan's footage and sound stay untouched (CLAUDE.md principle 3). *Later: needs a new overlay type in the renderer.* |
| Official moment pack | `staff_pick` | The official camera angles of the exact moment the fan filmed, to download. *Later: needs DIRECTOR (milestone 7).* |

**Festival perks: examples for the festival to choose from**

All values are placeholders that the festival sets.

| Perk | Unlocked by (example) | Why it works |
| --- | --- | --- |
| Free phone charge at the charging stand | `first_post` | Fans film all night, so their battery dies; cheap for the festival |
| Fast-lane entry the next day | `staff_pick` | Very visible at Beach, Please! gates |
| −20% at the merch stand | `nights` = 3 | Rewards fans who keep posting |
| Front-of-stage access for one set | `staff_pick` and `views_at_least` 100k (verified) | For the night's top creators only |
| Early-bird code for next year's ticket | `views_at_least` 50k (verified) | Brings the fan back next year |
| Entry into a meet & greet draw | `staff_pick` | Draws and raffles need a legal check (risk R2) |

GLOW never offers alcohol, age-restricted areas or cash: minors use the app (CLAUDE.md §4).

**Acceptance criteria**

1. **Given** my festival's catalogue, **when** I open "Perks", **then** I see:
   - unlocked perks: title, what it is, how to use it, the code (festival perks only), and the clip that unlocked it;
   - locked perks with their progress (e.g. "2 / 3 nopți", "4.200 / 10.000 vizualizări").
2. **Given** I link my first TikTok post for a festival, **then** its `first_post` perks unlock once and I see "Ai deblocat: <perk>".
3. **Given** a staff member approves one of my clips for repost (US-12), **then** the `staff_pick` perks unlock.
4. **Given** my crew makes a combined clip (US-10), **then** the `crew_edit` perks unlock for every member.
5. **Given** a verified post crosses a views threshold, **when** the stats refresh, **then** the views perk unlocks. With simulated stats it unlocks as "DEMO" and cannot be redeemed.
6. **Given** a digital perk unlocks, **then** GLOW applies it without any action from me:
   - the badge appears on my profile and clips;
   - the priority lane puts my next uploads first that night;
   - "Ales de festival" shows on the picked clip.
7. **Given** any perk, **then** it never unlocks twice and is never taken back.
8. **Empty:** with nothing unlocked I see how to unlock perks and a link to my clips. If my festival has no catalogue: "Perks în curând".

**Edge cases and validation**

- Two refreshes at the same time cannot unlock the same perk twice (unique per user and perk).
- Only clips and posts from the perk's festival count.
- The priority lane cannot starve other fans: at least every second job the worker starts is a normal one.
- A staff pick that is later changed to "rejected" does not take the perk back.

**Non-functional**

- Content: every perk must suit minors.
- Security: codes are random, 8 characters, and cannot be guessed.

**Out of scope:** a perk admin screen (the catalogue is a file), push notifications, the frame pack and the official
moment pack (later), anything with alcohol, age limits or cash.

**Dependencies:** US-04 (`first_post`), US-12 (`staff_pick`), US-10 (`crew_edit`), US-05 and US-06 (views), US-16 (redeeming festival perks).

---

### US-08 · Create a crew with my friends

**Team's words:** *"Faci grup cu prietenii"*

**Story:** As a **fan**, I want to create a crew with my friends from the festival, so that we can put our videos of the
same night together.

**Priority:** Should · **Estimate:** 5 (5) · **Tickets:** BE-10, FE-08

**Acceptance criteria**

1. **Given** I am signed in, **when** I tap "Crew nou", enter a name and pick the festival, **then** the crew is created with me as owner, and I get an invite link and code to share (the phone's share sheet, or copy).
2. **Given** a friend opens the invite link or types the code while signed in, **then** they see the crew's name and members and an "Intră în crew" button. After joining, the crew is in their "Crew-urile mele". If they are signed out, they sign in first and then return to the invite.
3. **Given** an unknown code, **then** "Codul nu e valid".
4. **Given** I am already a member, **then** the invite opens the crew.
5. **Given** the crew already has 8 members, **then** "Crew-ul e plin (8/8)" (A7).
6. **Given** I leave a crew, **then** the videos I dropped in it are removed from it.
   - If the owner leaves, ownership passes to the longest-standing member.
   - If the last member leaves, the crew and its videos are deleted.
7. **Empty:** with no crews I see what a crew is for, "Crew nou" and "Am un cod".

**Edge cases and validation**

- Name: 1–40 characters after trimming, emoji allowed.
- Codes are case-insensitive and avoid look-alike characters (0/O, 1/I).
- Members see each other's display names only, never their email addresses.
- Two people taking the last free place at the same time: only one gets in.

**Non-functional**

- Privacy: the join screen says that videos dropped in the crew are visible to its members. Joining means accepting that.

**Out of scope:** removing other members, new invite codes, crew chat, crews across several festivals.

**Dependencies:** US-01.

---

### US-09 · Drop our videos into the crew

**Team's words:** *"… si se da drop la video uri"*

**Story:** As a **crew member**, I want to drop my videos of the night into the crew, so that GLOW lines them up with my
friends' videos on the concert's timeline.

**Priority:** Should · **Estimate:** 8 (6) · **Tickets:** BE-11, FE-09

**Acceptance criteria**

1. **Given** I am in a crew, **when** I drop one or more videos (`.mp4`, `.mov`, `.m4v`, up to 1 GB each), **then** each uploads with its own progress bar and then shows "Se sincronizează…".
2. **Given** SYNC has placed the clips, **then** they appear on a shared timeline of the concert (one bar per clip, labelled with its member), and the stretches where 2 or more clips overlap are highlighted.
3. **Given** SYNC cannot place a clip (`unsure` / `not_found`), **then** it is listed apart as "Nu l-am găsit în concert" and is not used for the combined clip.
4. **Given** at least 2 placed clips overlap by 3 s or more, **then** "Faceți clipul crew-ului" becomes available (US-10). Otherwise the reason is shown: "Aveți nevoie de cel puțin 2 clipuri filmate în același moment".
5. **Given** the crew's videos, **then** every member sees them (poster, who dropped it, duration) and can preview them, but can remove only their own.
6. **Given** one file fails (type, size, no sound, upload error), **then** the error and a retry are shown on that file, and the other files carry on.
7. **Given** the crew already has 20 videos, **then** "Crew-ul are deja 20 de clipuri" (A7).
8. **Empty:** "Trageți aici videoclipurile din aceeași seară".

**Edge cases and validation**

- The same file dropped twice (same content hash): "Clipul e deja în crew" (409).
- SYNC shares the single editing worker, so a clip can wait behind edits. It shows "În așteptare" until SYNC starts.
- The crew's festival decides which event references SYNC searches (same rules as US-02).

**Non-functional**

- Performance: SYNC takes about 3 s per clip. The timeline refreshes every 3 s while any clip is waiting or syncing.
- Privacy: raw crew videos are visible to crew members only.

**Out of scope:** phone-to-phone sync when the festival has no official reference audio (Q9), adding clips from "Clipurile mele" instead of uploading the raw video (A8).

**Dependencies:** US-08, US-02 (event catalogue).

---

### US-10 · Get one combined clip from our crew's angles

**Team's words:** *"… iese produs combinat"*

**Story:** As a **crew member**, I want GLOW to make one clip that cuts between our angles of the same moment, so that we
get one video of our night to post.

**Priority:** Should · **Estimate:** 8 (8) · **Tickets:** BE-12, BE-13, FE-10

**Acceptance criteria**

1. **Given** the crew can combine (US-09 criterion 4), **when** any member taps "Faceți clipul crew-ului", **then** the studio shows GLOW dispatching SYNC → SENT → CREW → HOOK live, and the combined clip appears with the angles it used.
2. **Given** the combined clip:
   - its soundtrack is one member's own recording, continuous (CLAUDE.md §6), and nothing is added to it;
   - the picture cuts between members' angles on the beat, and every cut has a reason in the EDL;
   - no unusable picture (dark, blocked, too shaky, from LOOK) is shown.
3. **Given** the combined clip, **then** it opens with the strongest moment (HOOK) and passes every `glow.verify` check.
4. **Given** it is finished, **then** every member finds it on the crew page and can download it (A8).
5. **Given** a crew edit is already running, **then** the button shows its progress instead of starting another (409).
6. **Given** new videos were dropped after an edit, **then** "Faceți din nou" makes a new version and older versions stay.
7. **Given** the edit fails, **then** the plain reason and "Încearcă din nou" are shown.

**Edge cases and validation**

- Only 2 angles: they alternate. An angle that is unusable throughout is not used, and the report says so.
- Soundtrack choice: the member's recording that covers the longest overlap (A9).
- The window is limited to where the soundtrack's member was recording, which the EDL validator already enforces.

**Non-functional**

- Performance: under 3 minutes for 2–4 clips of 30–60 s.
- Fan footage is 100% of the clip; official cameras are not used in v1 (Q9).

**Out of scope:** official cameras in crew clips, a mosaic or grid layout (that is CHOIR), choosing angles by hand.

**Dependencies:** US-09. No EDL schema change expected: EDL v1 already takes several `fan` sources and one `audio.source`.

---

### US-11 · See which edit types perform *(staff)*

**Team's words:** *"Vreau sa vad ce tipuri de edit functioneaza"*

**Story:** As a **festival staff member**, I want to see which types of edits get the most views and shares, so that we
know which styles work. Later, GLOW's ECHO agent can learn from the same data.

**Priority:** Must, because the demo script (CLAUDE.md §10 step 5) shows the ECHO panel · **Estimate:** 8 (8) · **Tickets:** BE-14, FE-11

**Acceptance criteria**

1. **Given** I am signed in as staff, **when** I open "Ce funcționează", **then** for each edit dimension I see the median views and shares per type, with the number of clips behind each bar. The dimensions are:
   - opening moment (HOOK's kind);
   - clip length;
   - average shot length;
   - share of official cameras;
   - slow motion yes/no.
2. **Given** the data, **then** a headline sentence is computed from it (e.g. "Clipurile care încep cu țipătul de la drop au de 1,4× mai multe vizualizări"). It is never hard-coded.
3. **Given** the source switch, **then** I can choose "Date reale" (clips with linked posts and real TikTok stats) or "Date simulate" (the ECHO dataset). Simulated data is labelled "SIMULAT" on every chart and on the headline (CLAUDE.md principle 5).
4. **Given** a group with fewer than 5 clips, **then** it is greyed out as "prea puține clipuri" and is left out of the headline.
5. **Given** I filter by festival, **then** every chart and the headline update.
6. **Empty:** real data with no posts yet: "Încă nu sunt postări legate · vezi datele simulate".
7. **Given** a fan calls the endpoint, **then** it answers 403, and the fan UI never shows the screen.

**Edge cases and validation**

- A post with several snapshots counts with its latest one.
- Medians, not means, so one viral clip does not decide.
- Stats from the simulated provider never count as real data.

**Non-functional**

- Performance: under 500 ms for 10,000 clips.
- Accessibility: every value is also in text, not only in colour or bar length.

**Out of scope:** ECHO changing POW/HOOK parameters automatically (the learning loop), A/B tests, breakdown per artist (Q11), completion rate (hidden everywhere, team decision Q7).

**Dependencies:** US-01 (staff role), US-03 (edit features stored per clip); US-05 for real data.

---

### US-12 · Review the GLOW clips assigned to me *(staff)*

**Team's words:** *"Vreau sa vad clipurile editate automat asignate mie"*

**Team decision Q10:**
- The clips are every clip made by GLOW: each finished, checked GLOW edit, solo or crew.
- The terms (US-17) say the festival may use any video made by GLOW, so there is no per-clip consent.
- Each employee is assigned an equal share.

**Story:** As a **festival staff member**, I want GLOW's finished edits shared out evenly between me and my colleagues,
so that every clip is looked at once and I can pick the best ones to repost on the festival's accounts.

**Priority:** Should · **Estimate:** 8 (8) · **Tickets:** BE-15, FE-12

**Acceptance criteria**

1. **Given** a GLOW edit finishes and passes its checks, **then** it is assigned at once to the active staff member with the fewest clips still to review. On a tie, it goes to whoever received a clip longest ago. Over time everyone gets an equal share.
2. **Given** I open "De revizuit", **then** I see the clips assigned to me, newest first, and a counter of how many I have left. Each clip shows its poster, festival, event, time, song (from SYNC), caption, and the linked post's views if there is one.
3. **Given** I open a clip, **then** I get the before/after player, a download, and "Aprobă pentru repost" / "Respinge" with an optional note. The decision is saved with who made it and when.
4. **Given** the filters, **then** I can filter by status (nou / aprobat / respins) and by festival; "Mai multe" loads the next page.
5. **Given** a staff member is deactivated, **then** their clips that are not reviewed yet are shared out again, evenly, among the others.
6. **Given** a new staff member is added, **then** new clips go to them first until their open count catches up (this follows from criterion 1).
7. **Empty:** "Niciun clip de revizuit · totul e la zi".
8. **Given** a fan calls the staff endpoints, **then** they answer 403. A staff member sees only the clips assigned to them.

**Edge cases and validation**

- No active staff: clips wait unassigned, and are shared out evenly when someone is activated.
- Many edits finishing at once: assignment runs inside one transaction, so the counts stay even.
- A crew edit counts as one clip. Failed edits are never assigned.
- The fan accepted the terms version with the usage clause (US-17); clips of accounts that did not are never assigned.

**Non-functional**

- Privacy: staff see the fan's display name (or "Fan #<short id>") and the linked TikTok @handle, which the repost credits. Never the email address.
- Audit: who reviewed what, and when, is stored.

**Out of scope:** reposting from GLOW, messaging the fan, DIRECTOR highlights from official cameras, a lead reassigning
clips by hand, per-festival staff teams (Q17).

**Dependencies:** US-01 (staff role), US-03, US-17 (terms).

---

### US-13 · Follow the stats of festival videos posted without GLOW

**Team's words:** *"we want the agents that follow the stats of edited videos to also work on videos not posted with glow"* (added 2026-12-12)

**Team decision Q15:** these posts never count for perks; they are used only for analysis.

**Story:** As a **fan**, I want to add the festival TikToks I posted without GLOW, so that GLOW's stats agents follow them
too. As **festival staff**, I want to compare posts made with and without GLOW, so that we can measure what GLOW adds to
fans' reach.

**Priority:** Should · **Estimate:** 5 (5) · **Tickets:** BE-16, FE-13

**Acceptance criteria**

1. **Given** I am signed in, **when** I tap "Urmărește un TikTok" on "Clipurile mele", paste the link of a festival video I posted without GLOW and pick its festival, **then** GLOW checks it as in US-04 (exists, public) and lists it under "Postări fără GLOW" with a "fără GLOW" tag.
2. **Given** a followed post without GLOW, **then** its stats are followed exactly like a GLOW post's (US-05):
   - first snapshot at once, then every 15 min for 30 days, and manual refresh at most once a minute;
   - "simulat" or "TikTok" label, and "verificat" once TikTok is connected (US-06).
3. **Given** the video is already followed (as a GLOW post or as a post without GLOW), **then** "Video-ul e deja urmărit" (409).
4. **Given** the link is not a TikTok video, the video is private or deleted, or TikTok does not answer, **then** I see the same messages as in US-04 and nothing is saved.
5. **Given** I tap "Nu mai urmări" and confirm, **then** the post and its stats are removed.
6. **Given** a post without GLOW, **then** it never unlocks perks and never shows in perk progress.
7. **Given** I am staff, **when** I open "Ce funcționează", **then** I see "Cu GLOW vs fără GLOW" per festival (posts, median views and shares).
   - Real data counts only verified posts with real TikTok stats; simulated data is labelled.
   - Groups under 5 posts are greyed out.
8. **Empty:** with no post without GLOW I see what this is for and "Urmărește un TikTok".

**Edge cases and validation**

- At most 50 followed posts without GLOW per fan (A14).
- The festival is required, because the comparison is per festival.
- To attach a post followed without GLOW to a GLOW clip, the fan stops following it, then links it to the clip (no "move" in v1).

**Non-functional**

- Performance: the same refresh job and rate limits as US-05; no load on the editing worker.
- Privacy: only public post metadata and counts are stored. Staff see aggregates only, never a fan's individual posts made without GLOW.

**Out of scope:** a comparison for fans (these posts are for analysis, Q15), finding posts automatically (by hashtag,
sound or place), following other people's posts, Instagram/YouTube.

**Dependencies:** US-04 (link checks), US-05 (stats job); US-06 for real numbers; US-11's dashboard for the staff part.

---

### US-14 · Upload an event's reference recording *(staff)*

**Team's words (answer to Q3):** *"An employee uploads a long clip as reference; if the platform doesn't have a stream /
clip reference from that event, an insert cannot be done."*

**Story:** As a **festival staff member**, I want to create an event (festival, stage, night, times) and upload its long
reference recording, so that fans can upload clips from that event and GLOW can sync them to the concert and use its
official picture.

**Priority:** Must, because no fan upload is possible without a reference · **Estimate:** 8 (8) · **Tickets:** BE-17, FE-14

**Acceptance criteria**

1. **Given** I am staff, **when** I open "Evenimente", **then** I see the events per festival with their reference status: "fără înregistrare", "se încarcă", "se procesează", "gata" or "eroare".
2. **Given** I create an event, **then** I give:
   - festival, stage, night label, and start and end time (Europe/Bucharest);
   - optionally, the set list (artist, and start/end time inside the recording), which SYNC uses for artist and song and HOOK for its captions.
3. **Given** an event, **when** I upload its reference, **then** I can send a long video (`.mp4`, `.mov`, `.m4v`) or an audio-only file (`.wav`, `.m4a`, `.mp3`) up to 10 GB, with a progress bar, plus the wall-clock time at which the recording starts.
4. **Given** a video reference, **then** it also becomes the event's stage camera (role `close`), so POW can cut to it. With an audio-only reference there are no official cutaways; the edit uses the fan's footage only.
5. **Given** the upload finished, **then** GLOW processes it once: checks it has sound, fingerprints the whole recording for SYNC, and warms the analysis cache (US-15). The status becomes "gata" and shows the duration and how long processing took.
6. **Given** the reference is "gata", **then** fans can upload clips from that event (US-02 criterion 6). Before that, they cannot.
7. **Given** I replace a reference (wrong file), **then** new fan uploads use the new one, while clips already edited keep their results. The cache never mixes the two files (US-15).
8. **Given** an error, **then** I see its reason and can retry: wrong type, no sound, over 10 GB, broken upload (restart it), processing failed.
9. **Given** a fan calls these endpoints, **then** they answer 403.

**Edge cases and validation**

- Several stages on the same night are separate events. Two events on the same stage cannot overlap in time.
- A recording shorter than the event: fans whose time falls outside it get "Nu avem încă înregistrarea oficială pentru acest moment".
- The set list may be empty. SYNC then gives no artist or song, and HOOK writes captions without them (existing behaviour).

**Non-functional**

- Performance: the upload streams to disk; the file is never held in memory. Processing a 1-hour recording should take about a minute (the fingerprint alone measured about 14 s, CLAUDE.md §5).
- Storage: references are kept indefinitely (Q12), so watch the disk (risk R1).
- Security: staff only.

**Out of scope:** live streams (Q18), resumable uploads, extra official angles per event (drone, crowd). v1 has only the
reference camera; POW already works with only a stage camera (`glow/agents/pow.py:153`).

**Dependencies:** US-01 (staff role). US-15 warms the cache, but US-14 can ship without it.

---

### US-15 · Analyse each part of a reference only once *(cache)*

**Team's words (answer to Q3):** *"If 2 users (not staff) need to use the same part of the clip reference, the system
doesn't need to analyze the video twice: we need a caching system for a type of insert."*

**Story:** As the **festival running GLOW at scale**, I want every part of a reference recording analysed only once,
whoever's clip needs it, so that thousands of clips of the same moment are edited faster and cheaper.

**Priority:** Should · **Estimate:** 3 (3) · **Tickets:** BE-18

**Acceptance criteria**

1. **Given** fan A's clip used a part of a reference (e.g. 12:00–12:30), **when** fan B's clip covers the same part, **then** GLOW reuses the stored analysis of that part (beats, drops, decoded reference sound) instead of computing it again. B's run report says "cache: hit".
2. **Given** B's clip only partly overlaps A's, **then** only the parts not yet analysed are computed. The reference is cut into fixed chunks, and the cache works per chunk.
3. **Given** each kind of analysis (the "type of insert"), **then** it has its own cache entries:
   - the SYNC fingerprint of the whole recording (already cached today);
   - the music map (beats and drops) per chunk;
   - the decoded reference sound per chunk.
   A new kind can be added without touching the others.
4. **Given** the analysis code changes, **then** old entries are not reused, because the version is part of the key.
5. **Given** a reference is replaced (US-14), **then** the old file's entries are never used for the new one, because the file's hash is part of the key.
6. **Given** two clips need the same missing chunk at the same moment, **then** it is computed once: the second clip waits for the first.
7. **Given** the cache, **then** quality is unchanged. With an empty cache and with a warm one, the synthetic phones `fan_01`…`fan_06` keep the current results: beats within the existing tolerance, the same drops, every `glow.verify` check passing.

**Edge cases and validation**

- A corrupt or half-written entry is recomputed, never used.
- Analyses that need context at chunk edges (beats near a boundary) compute each chunk with a margin.

**Non-functional**

- Performance: measure the reference-side time per clip with an empty and a warm cache on `fan_01`…`fan_06`, and report both.
- Storage: entries live under `runs/cache/` and are kept indefinitely; the doctor check reports the cache size.

**Out of scope:** caching fan-side analyses (every fan clip is different), a cache shared between several servers.

**Dependencies:** US-14 (references). It can be built first on the synthetic reference.

---

### US-16 · Redeem perk codes at the festival *(staff)*

**Story:** As a **festival staff member** at a gate, stand or merch point, I want to check a fan's perk code and mark it
used, so that each festival perk is given only once.

**Priority:** Could · **Estimate:** 5 (4) · **Tickets:** BE-19, FE-15

**Acceptance criteria**

1. **Given** I am staff, **when** I type a code on "Validează perk", **then** I see the perk, its festival, and whether it is valid, already used (when, by whom) or DEMO.
2. **Given** a valid code, **when** I tap "Folosește", **then** it is marked used with my name and the time, and the fan's wallet shows "folosit".
3. **Given** a code that is already used, DEMO or unknown, **then** I see "Folosit deja la <ora>", "Cod DEMO · nu se acordă" or "Cod invalid".
4. **Given** two staff members redeem the same code at the same moment, **then** only one succeeds.
5. **Given** a fan calls these endpoints, **then** they answer 403.

**Edge cases and validation**

- Codes are case-insensitive and avoid look-alike characters.
- No network at the gate: redemption needs a connection, so a plain error is shown.

**Non-functional**

- Security: at most 30 code checks per minute per staff member, so codes cannot be guessed by trying.

**Out of scope:** scanning a QR code with the camera (later), offline redemption.

**Dependencies:** US-07.

---

### US-17 · Accept the terms at sign-up

**Team's words (answer to Q10):** *"On terms and conditions say that any video made by GLOW can be used."*

**Story:** As the **festival**, I want every fan to accept GLOW's terms when they create an account, including that the festival may
use any video GLOW makes, so that staff can repost GLOW clips without asking each time.

**Priority:** Must, because US-12 and any reuse of clips depend on it · **Estimate:** 3 (3) · **Tickets:** BE-20, FE-16

**Acceptance criteria**

1. **Given** I create an account, **then** the form shows the terms' plain summary, "Orice clip făcut de GLOW poate fi folosit de festival (repostat, cu creditare)", with a link to the full text and an "Accept termenii" checkbox. I cannot create the account without ticking it.
   - **Given** a new version of the terms, **then** at my next sign-in I see it before anything else, and accept it or leave.
2. **Given** I accept, **then** the version and the time are stored, and I am not asked again until a new version.
3. **Given** I have not accepted the current version, **then** uploads (including crew uploads) answer 403 `terms_not_accepted` and the app shows the terms again.
4. **Given** I am signed in or out, **then** the terms page is always reachable, from the menu and from the sign-in screen.
5. **Given** a clip whose owner has not accepted a version with the usage clause, **then** it is never assigned to staff (US-12).

**Edge cases and validation**

- The festival's legal team writes the text (Q19). Until then a placeholder text is used, clearly marked "draft".
- Minors: whether 14–16-year-olds need a parent's consent is a legal question (risk R2).

**Non-functional**

- Audit: every acceptance stores the user, the terms version and the time.

**Out of scope:** writing the legal text (the festival provides it), per-clip consent (replaced by the terms, decision Q10).

**Dependencies:** US-01.

---

### US-18 · Reset a forgotten password *(follows from the email/password decision)*

**Why it exists:** with email and password, some fans will forget their password. Without a reset, they lose access to
their clips. The team did not list this story; it follows from the decision to use email and password, and the team can
drop it.

**Story:** As a **fan**, I want to reset my password through a link sent to my email, so that I can get back into my account.

**Priority:** Should · **Estimate:** 5 (4) · **Tickets:** BE-21, FE-17

**Acceptance criteria**

1. **Given** I tap "Am uitat parola" and enter my email, **then** I see "Dacă există un cont cu acest email, ți-am trimis un link". The message is the same whether or not the account exists.
2. **Given** the email has an account, **then** a link arrives by email. It works once, for 30 minutes.
3. **Given** I open the link, **when** I choose a new password (same rules as US-01), **then** the password changes, all my other sessions are signed out, and I am signed in.
4. **Given** the link has expired or was already used, **then** I see "Linkul a expirat · cere altul".
5. **Given** more than 3 links are requested for one email within an hour, **then** the extra requests send nothing, and the fan still sees the same message, so the form cannot be used to spam someone.
6. **Given** the email provider fails, **then** the request is logged and retried once, and the fan still sees the same message.

**Edge cases and validation**

- Staff accounts use the same flow.
- A new link makes older links void.

**Non-functional**

- Security: the token is 32 random bytes, stored hashed, single use, valid for 30 minutes.
- Privacy: the email contains only the link and a short explanation.

**Out of scope:** confirming the email at sign-up, sign-in by email link, SMS.

**Dependencies:** US-01. External: an email provider (Q16).

---

### US-19 · Play along with Licu, GLOW's mascot *(gamified perks)*

**Team's words (2026-12-12):** *"The frontend tasks for the perks should be gamified and contain a mascot."*

**Story:** As a **fan**, I want my perks to feel like a game, with a mascot that cheers me on, so that I enjoy posting my
GLOW clips and come back every night of the festival.

**Priority:** Could (it builds on US-07; it is also a strong moment for the pitch) · **Estimate:** 8 (6) · **Tickets:** FE-18, FE-19

**The mascot: Licu, the firefly (proposal, Q20)**

- **Who:** Licu is a firefly ("licurici"). It glows, it comes out at night, and it fits GLOW's universe of planets and stars. Licu is an original character, drawn as a small SVG by the team, so there are no rights to buy.
- **Look:**
  - a round body with a glowing tail light that gets brighter as the fan's **glow level** rises;
  - big eyes, small wings;
  - one accessory per festival skin: neon-green triangle sunglasses at Beach, Please! (the triangle the app already uses), a ringed-planet helmet at NIBIRU.
- **Moods:** idle (floats, slow pulse), happy, celebrating (loop and sparks), thinking (while an edit runs), sleepy (nothing yet), pointing (a tip), and holding a little "simulat" sign whenever it shows simulated numbers.
- **Voice:** short Romanian lines, at most 80 characters, friendly and never pushy. For example:
  - "Hai să-ți aprindem prima stea ✨"
  - "Încă o noapte și ai −20% la merch"
  - "Cifrele astea sunt simulate până conectezi TikTok"

**How the perks become a game**

| Mechanic | What the fan sees | Where the data comes from |
| --- | --- | --- |
| Constellation | Each perk is a star on the festival's sky. Unlocked stars shine; locked stars are dim, with a progress ring. | BE-09 `GET /api/me/perks` (FE-07) |
| Glow level | Licu's light and a level name: Scânteie → Licurici → Stea → Supernova. It goes up with real unlocked perks, never down. | Counted in the app from the unlocked, non-DEMO perks |
| Tonight's quests ("Misiunile serii") | At most 3 things the fan can do now: link your first post, come back one more night, make a crew clip. A staff pick shows as a "surpriză" with no task. | Locked perks and their progress |
| Unlock celebration | Once per perk: Licu celebrates, the star lights up; skippable | Perks unlocked since the last visit |
| Share card | A story-sized picture of the badge, with Licu, the festival's name and colours, and "făcut cu GLOW", to post on stories. **More reach for the festival.** | Drawn in the browser |

**Guardrails** (minors use the app, CLAUDE.md §4; honest demo, §5)

- No random rewards or loot boxes.
- No streaks that are lost, and no guilt messages.
- No countdown pressure, no leaderboards, no push notifications.
- Only rules GLOW can trust raise the level (US-07). DEMO perks glow dashed and never count.
- Licu never presents simulated numbers as real, and never promises views.

**Acceptance criteria**

1. **Given** I open "Perks", **then** Licu greets me, glowing as bright as my glow level, and I see my constellation and at most 3 quests for tonight.
2. **Given** a perk unlocked since my last visit, **when** I open the app, **then** I see its celebration once: Licu celebrates and the star lights up. I can skip it.
3. **Given** an unlocked perk, **when** I tap "Distribuie", **then** a story-sized picture of the badge is shared through the phone's share sheet, or downloaded. A DEMO perk's picture carries a "DEMO" watermark.
4. **Given** the numbers on screen are simulated, **then** Licu holds the "simulat" sign and its line says so.
5. **Given** I have no clips, no perks or no crew yet, **then** Licu explains in one sentence what to do next.
6. **Given** I turn on "Ascunde-l pe Licu", **then** it disappears everywhere, and every screen still works without it.
7. **Given** my device asks for reduced motion, **then** Licu keeps still poses and the celebrations are static.
8. **Given** I am staff, **then** Licu never appears on staff screens.

**Edge cases and validation**

- A level never goes down, even if a post is unlinked.
- Several perks unlocked at once: one celebration that shows them all.
- A festival without a catalogue: Licu says "Perks în curând" and there is no constellation.
- Licu stays out of the way of the studio's agent animation and of the before/after videos.

**Non-functional**

- Performance: Licu is SVG animated with GSAP (already in `web/package.json`), under 30 KB, with no extra WebGL, and runs smoothly on a mid-range phone.
- Accessibility: Licu is decorative (`aria-hidden`); its lines are real text in an `aria-live` region; the constellation also has a plain list view.

**Out of scope:** leaderboards, random rewards, notifications, sounds, a 3D Licu, Licu stickers or merch (a later idea for the festival).

**Dependencies:** US-07 (BE-09's perks data, FE-07's constellation), US-04 (linking the first post). Q20: the team approves Licu's name and look before animation starts.

---

### US-20 · One CHOIR clip from many phones at the same chorus

**Where it comes from:** CLAUDE.md §5 (the CHOIR agent) and §10 step 4 ("CHOIR clip made from all the phones at the same
chorus"). The first version of this plan left CHOIR out; it was added on 2026-12-12 because it is part of the stage demo.

**Story:** As the **festival's content team**, I want one clip that cuts between many fans' phones singing the same
chorus, so that the festival's and the artist's accounts get a post that shows the whole crowd.

**Priority:** Must (stage demo, CLAUDE.md §10 step 4) · **Estimate:** 5 (5) · **Tickets:** BE-22

**Acceptance criteria**

1. **Given** several fan clips of the same event and a part of the concert (a section such as the chorus of "Talk", or a start and end time), **when** CHOIR runs, **then** one clip comes out that cuts between the phones on the beat, over one phone's continuous sound.
2. **Given** a phone whose SYNC is not `ok`, or that does not cover the chosen part, **then** it is left out, and the report says why.
3. **Given** a phone whose picture is unusable at a moment (LOOK: dark, blocked, too shaky), **then** it is not shown at that moment.
4. **Given** phones where the fan is singing at that moment (SENT), **then** they are preferred: the clip is about the crowd singing.
5. **Given** the result, **then** it passes every `glow.verify` check. All of it is fan footage, and nothing is added to the sound (CLAUDE.md §4).
6. **Given** fewer than 2 usable phones for the chosen part, **then** CHOIR stops with a plain reason and renders nothing.
7. **Given** the report, **then** it lists every phone used and for how long, so the festival can credit the fans.

**Edge cases and validation**

- The soundtrack is one phone's recording that covers the whole part; the phone with the least nearby talking is chosen (SENT).
- No phone is shown twice in a row. Phones take turns, so every usable phone appears.
- A part longer than the output's maximum length is cut on the beat.

**Non-functional**

- Performance: 6 phones of 10–30 s in under 2 minutes, the same target as one fan clip (CLAUDE.md §7).
- Privacy: CHOIR shows many fans at once. It uses only clips uploaded to GLOW (terms, US-17; Q21), and never face recognition (CLAUDE.md §4).

**Out of scope:**
- a mosaic or grid of several phones at once (needs a new layout in the EDL and the renderer);
- a button for staff in the app (needs BE-04 and BE-17; a later ticket);
- choosing among thousands of phones (v1 is checked with the 6 synthetic phones);
- choosing phones by hand.

**Dependencies:** none for a first version from the command line, on the synthetic footage, like CREW (BE-12). It reuses SYNC, SENT, POW's beat and LOOK helpers, and HOOK, which are all merged.

---

### US-21 · GLOW plans the edit with an LLM, inside the rules *(milestone 6)*

**Where it comes from:** CLAUDE.md §5 (GLOW, the orchestrator, "asks an LLM (tool calling) to produce an Edit Decision
List … Validates the EDL, then renders"), §9 milestone 6, and HOOK's note that "the LLM writes better captions from the
same facts". Added on 2026-12-12: the first plan left it out.

**Story:** As a **fan**, I want GLOW's AI to choose the moments and write the caption of my clip from what the agents
measured, and tell me why it cut where it did, so that my clip feels made for me and I trust what GLOW did with my video.

**Priority:** Must · **Estimate:** 8 (7) · **Tickets:** BE-23, FE-20

**Why Must:** the rule-based edit already works, but the LLM is the "AI agents" part the jury will look for, and
CLAUDE.md §5 defines GLOW by it.

**How it works (v1)**

1. The agents run as today: SYNC → SENT → POW → HOOK, or CREW / CHOIR → HOOK. Their EDL is the **rule-based plan**.
2. GLOW sends the LLM a compact list of facts plus that plan:
   - facts: the event, the artist and song only when SYNC is `ok`, SENT's peaks, beats and drops, LOOK's unusable stretches, the official cameras that can be used;
   - the rule-based plan;
   - the fixed rules: CLAUDE.md §4, the style guide, the EDL schema.
3. The LLM returns an EDL through a tool, with a plain-language reason for its changes. Examples of what it may change:
   - a better caption;
   - a different opening moment among SENT's peaks;
   - where a cutaway goes;
   - the clip's start and end.
4. `glow.edl.validate()` checks it. Problems go back to the LLM in plain words, and it gets at most 2 more tries.
5. If the LLM still fails, does not answer in time, refuses, or no API key is set, GLOW renders the rule-based plan and says so. **The demo can never break because of the LLM.**

**Acceptance criteria**

1. **Given** a fan clip, **when** GLOW runs, **then** the studio shows a "GLOW planifică montajul" step between HOOK and the render, with a one-line result (e.g. "GLOW: deschid cu țipătul de la drop, caption nou").
2. **Given** the LLM's EDL passes the validator, **then** it is rendered and passes every `glow.verify` check, exactly like a rule-based EDL.
3. **Given** the LLM's EDL breaks a rule (fan footage under 60%, an official camera while SYNC is not `ok`, sound that was never recorded…), **then** the problems go back to the LLM, and after at most 3 tries in total GLOW uses the rule-based plan.
4. **Given** the LLM fails, times out, refuses, or no key is set, **then** the rule-based plan is rendered, the run report says "plan: reguli", and the clip is still ready within the 2-minute target.
5. **Given** a finished clip, **when** I open the result, **then** I see "De ce așa" with 2–4 short reasons in Romanian, taken from the LLM's report (or from the rules' reasons when the rules planned it).
6. **Given** the caption, **then** it uses only facts GLOW measured or was given: it names the artist and song only when SYNC is `ok`, and keeps HOOK's limits (≤ 90 characters, ≤ 3 lines, every character drawable).
7. **Given** any run, **then** `glow.json` records which plan was used (`llm` or `rules`), the number of tries, the validator's problems, the tokens used and the seconds taken.

**Edge cases and validation**

- The LLM never sees raw audio or video, only the agents' measured facts (CLAUDE.md §11: debuggable, explainable).
- An EDL that refers to a file, camera or moment not in the facts is refused by the validator (cuts outside the files, sources that do not exist).
- The same clip run twice may get a different caption. That is accepted; the rules' plan stays deterministic.

**Non-functional**

- Performance: the planning step adds at most 30 s per clip (20 s until the real-API runs of 13 Dec 2026: Claude took 8.7–29.6 s) and keeps the whole run under 2 minutes (CLAUDE.md §7). On timeout, the rules' plan is used.
- Cost: the fixed rules and schema are cached (prompt caching), and only the clip's compact facts change per request. Tokens and cost per clip are logged.
- Privacy: no faces or images go to the LLM; the facts are numbers and labels. The server's API key lives in its git-ignored env file.
- Honesty (CLAUDE.md §4.3): the LLM can only rearrange real footage and change gains within the validator's limits. It cannot add sound or footage.

**Out of scope:** the LLM watching the video (vision), choosing official cameras that POW did not offer, a chat with
the fan about the edit, fine-tuning, and ECHO's learning loop.

**Dependencies:** none. It wraps the agents and the validator that are already merged. Fans see the reasons once FE-20 is built.

---

### US-22 · Staff make a CHOIR clip for an event, in the app *(milestone 7)*

**Where it comes from:** the CHOIR agent works from the command line (BE-22), but nobody can start it from the app.
Added 2026-12-13 for milestone 7.

**Story:** As a **festival staff member**, I want to pick an event and a part of the concert (e.g. the chorus of "Talk")
and get one CHOIR clip from all the fans' phones, so that the festival's and the artist's accounts get the crowd clip
without anyone touching the command line.

**Priority:** Should (stage demo step 4 can also use a CHOIR render made from the command line) · **Estimate:** 8 (6) · **Tickets:** BE-24, FE-21

**Acceptance criteria**

1. **Given** I am staff, **when** I open "CHOIR", pick an event and a part (a section of the set list, or a start and end time), **then** I see how many phones cover that part before I start.
2. **Given** at least 2 phones cover the part, **when** I tap "Fă clipul CHOIR", **then** the studio follows the run live (SYNC → SENT → CHOIR → HOOK → render) and the result shows the clip and the list of phones used, for crediting.
3. **Given** fewer than 2 phones cover the part, **then** the button is disabled, with the reason ("Doar un telefon a filmat refrenul").
4. **Given** a CHOIR run of that event is already queued or running, **then** I follow it instead of starting another.
5. **Given** the finished clip, **then** I can download it, and it appears in the event's CHOIR list.
6. **Given** a fan calls these endpoints, **then** they answer 403.

**Edge cases and validation**

- Only clips of fans who accepted the terms with the usage clause are used (US-17; Q21: do the terms cover uploaded clips?).
- A fan's clip that is deleted or still being edited when the run starts is left out, and the report says so.

**Non-functional**

- Performance: the run goes through the same single editing worker as fan clips; the studio shows "În așteptare" while it waits.
- Privacy: the credit list shows fan labels (`Fan #…`) and linked TikTok handles, never emails.

**Out of scope:** the mosaic layout, choosing phones by hand, CHOIR for crews.

**Dependencies:** BE-22 (the agent, merged), BE-17 (events), BE-04/BE-05 (stored fan clips).

---

### US-23 · DIRECTOR cuts festival highlights from the official cameras *(milestone 7)*

**Where it comes from:** CLAUDE.md §5 (DIRECTOR: "festival-style highlight clips + a moment library POW can use"),
milestone 7. `glow/agents/director.py` is a stub that raises an error.

**Story:** As the **festival's content team**, I want GLOW to find the night's big moments in the official cameras (the
drops, the pyro, the loudest crowd) and cut short vertical highlights from them, so that the festival posts its own
highlights within minutes of a set ending.

**Priority:** Could (CLAUDE.md lists DIRECTOR as lower priority) · **Estimate:** 8 (8) · **Tickets:** BE-25, BE-26

**Acceptance criteria**

1. **Given** an event's official cameras (the reference and any other angles in its metadata), **when** DIRECTOR runs, **then** it writes a moment library: every moment with its master time, kind (drop, pyro, crowd peak, chorus), camera and score.
2. **Given** the moment library, **then** DIRECTOR renders the top N moments (default 3) as vertical highlight clips of 10–20 s, cut on the beat in the festival's style (style guide §4).
3. **Given** a highlight, **then** its sound is the official camera's own recording, untouched, and it passes every `glow.verify` check in the new "official highlight" mode (BE-25).
4. **Given** a highlight clip, **then** it is never mixed into a fan's clip as if it were the fan's (CLAUDE.md §4.2): fan edits keep their own rules.
5. **Given** a recording with no clear moment, **then** DIRECTOR says so and renders nothing.

**Edge cases and validation**

- A camera that does not cover a moment is never used for it.
- Pyro is found from sudden brightness, drops from the music map (`glow/music.py`), crowd peaks from the sound's energy; every moment's score comes with its reasons.

**Non-functional**

- Performance: a 1-hour recording analysed in under 5 minutes; the analysis reuses the reference cache (BE-18).
- Privacy: no face recognition; official cameras only (never CCTV, CLAUDE.md §4.4).

**Out of scope:** POW using the moment library inside fan edits (later), a DIRECTOR screen in the app (later), choosing moments by hand.

**Dependencies:** none for the command line on the synthetic official cameras (stage, drone, behind the artist).

---

### US-24 · ECHO proposes edit settings from what performs, and staff apply them *(milestone 9)*

**Where it comes from:** CLAUDE.md §5 (ECHO: "updated style/edit parameters"), milestone 9. The staff insights panel
(US-11) shows what performs, but nothing changes the edit rules yet.

**Story:** As a **festival staff member**, I want ECHO to propose new edit settings from what performs (e.g. "open with
the scream at the drop", "shots of 1–2 s"), with the evidence, and to apply them with one tap, so that GLOW's edits keep
improving without anyone touching the code.

**Priority:** Should (stage demo step 5 shows the ECHO panel; this makes it do something) · **Estimate:** 8 (8) · **Tickets:** BE-27, FE-22

**Acceptance criteria**

1. **Given** the insights data (real verified stats, or the simulated dataset), **when** ECHO runs, **then** it proposes values for a small set of edit settings:
   - the order of preferred opening moments (HOOK);
   - the target shot length and the target clip length (POW);
   - the share of official cameras at drops, never below the fan's 60% (POW).
   Each value shows its evidence (groups compared, number of clips, change in median views).
2. **Given** a group under 5 clips, **then** it never drives a proposal.
3. **Given** a proposal, **when** a staff member taps "Aplică", **then** the new settings are used by every edit started from then on, and the run reports say which settings version they used.
4. **Given** a proposal built from simulated data, **then** it is labelled "SIMULAT" everywhere, including in the run reports of the edits that use it.
5. **Given** the applied settings, **then** every edit still passes the validator: the settings can only move inside the rules (CLAUDE.md §4).
6. **Given** a bad change, **when** a staff member taps "Revino", **then** the previous version is active again.
7. **Given** a fan calls these endpoints, **then** they answer 403.

**Edge cases and validation**

- ECHO never applies settings by itself: a staff member always decides.
- Two staff members applying at once: the last one wins, and the history shows both.

**Non-functional**

- Explainable: every proposal can be read as plain sentences on the dashboard.
- Audit: every applied version stores who applied it and when.

**Out of scope:** automatic A/B tests, per-fan settings, changing SENT or SYNC.

**Dependencies:** US-11 (insights, merged), BE-14 (edit features).

---

### US-25 · The demo cannot fail: backups for every step and timings on real footage *(milestone 10)*

**Where it comes from:** CLAUDE.md §10 step 6 ("a pre-rendered backup exists for every step") and §7 (the 2-minute
target). `demo/backup_render.mp4` does not exist yet, and nothing has been timed on real footage.

**Story:** As the **team on stage**, I want a checked backup of every demo step and real timings, so that if the venue's
network, the server or a run fails, the demo goes on and we know how long each step really takes.

**Priority:** Must (stage demo) · **Estimate:** 8 (7) · **Tickets:** BE-28, BE-29, FE-23

**Acceptance criteria**

1. **Given** the demo footage, **when** the team runs the backup script, **then** it renders and checks a backup for every step of CLAUDE.md §10:
   - the solo fan edit (`demo/backup_render.mp4`);
   - a CREW edit;
   - the CHOIR chorus;
   - the agents' JSON results that the studio replays.
   Each passes every `glow.verify` check.
2. **Given** the backups, **then** a manifest lists each file, the footage it came from, the time it was made, and whether the footage is simulated.
3. **Given** a run fails on stage, **when** the app falls back, **then** it plays the real backup of that step, labelled "înregistrare de rezervă", never presented as live.
4. **Given** real footage, **when** the timing script runs, **then** it reports the seconds per step and in total for each clip, against the 2-minute target, in `docs/timings.md`.
5. **Given** the runbook, **then** anyone on the team can follow the demo step by step, including which backup to show when.

**Edge cases and validation**

- The backups are large video files, so they are not committed: the script writes them to `demo/` (git-ignored), and the runbook says where the copies live (demo laptop, server).
- A backup made from the synthetic footage is labelled simulated, like the footage (CLAUDE.md §8).

**Non-functional**

- Honesty (CLAUDE.md §4.5): a backup is always labelled as a backup.

**Out of scope:** recording a full video of the demo, load testing the server.

**Dependencies:** the agents (merged), CREW and CHOIR (merged). Real timings need Steze's footage.

---

### US-26 · Every change is tested before it merges, and deploys are one click with a smoke test *(CI/CD)*

**Where it comes from:** the repo has no `.github/workflows/`. The tests and the web build run only when someone runs
them locally, and deploys are manual (`docs/deploy.md`). With several workers merging in parallel before the stage demo,
a broken merge would only show up on the server. Added on 2026-12-13.

**Story:** As the **team**, I want every pull request tested automatically and the server deployed with one click and
checked right after, so that nothing broken reaches `main` or the demo server.

**Priority:** Must (it protects the stage demo) · **Estimate:** 8 (6) · **Tickets:** BE-30, FE-24, BE-31

**Acceptance criteria**

1. **Given** a pull request, **when** it is opened or updated, **then** the backend tests run in the Docker image and the web app is built and tested, and the PR shows a pass or fail for each.
2. **Given** a failing check, **then** the PR cannot be merged into `main` (branch protection requires the checks).
3. **Given** a push to `main`, **then** the same checks run on `main`.
4. **Given** a team member starts "Deploy" in GitHub Actions, **then** the server pulls `main`, rebuilds the image only when it changed, restarts the API, and runs the smoke test against the live address.
5. **Given** the smoke test fails, **then** the deploy run fails with the failing step, and its log shows the previous commit and the command to go back to it.
6. **Given** the server, **then** it runs a production setup: no `--reload`, and the code baked into the image instead of the repo folder mounted live.

**Edge cases and validation**

- Tests that need footage are skipped in CI, as they are locally (`tests/conftest.py` `needs_footage`); the CI summary lists how many were skipped.
- The smoke test's throwaway account and clip are marked as test data, so they never land in the staff queue, perks or ECHO.
- Two deploys at once: the second waits (one deploy at a time).

**Non-functional**

- Speed: the CI finishes in under 10 minutes, thanks to the Docker layer and npm caches.
- Security: the server's SSH key is a GitHub secret, scoped to a deploy user that can only update the GLOW folder and restart its container. No secret is printed in a log.

**Out of scope:** deploying every merge automatically (the team decides, Q22), preview servers per PR, rolling back with one click.

**Dependencies:** none. External: an SSH deploy key for the server, added as a GitHub secret (Q22).

---

### US-27 · GLOW looks like a real product: a design system and the fan's demo path

**Where it comes from:** the team (2026-12-13): the current UI "screams AI slop". An audit of `web/src` on 2026-12-13 found:
- sci-fi HUD frames with corner brackets on 22 panels, with uppercase mono "kicker" labels above them (34 uppercase rules, 62 letter-spacing rules);
- 98 distinct colours, of which only about 15 are tokens, and 91 separate `font-size` declarations in `e.css`, so there is no type scale;
- 56 box shadows, 11 text glows, 20 gradients, 11 blurred-glass panels and 48 animations;
- space metaphors in the copy ("Orbita ta", "Misiune încheiată", "univers") and a 3D universe behind every screen;
- placeholder numbers that look invented ("214 telefoane", 1.2M views), and the "simulat" label written 219 times in different styles.

The jury includes the festival's own web developer, so the app must look built, not generated.

**Story:** As a **fan** (and as the jury watching the demo), I want GLOW to look like a calm, confident festival product,
with clear type, few colours and the festival's brand where it counts, so that I trust it with my videos and the demo
reads as a real product.

**Priority:** Should (stage impression; do it after the Must work) · **Estimate:** 8 (8) · **Tickets:** FE-25, FE-26

**Design direction (proposal, Q23)**

- **Restraint:** one display font and one text font (the current mono only for numbers and times), a 6-step type scale, an 8-px spacing grid, and a small palette as tokens: background, surface, line, text, muted, one accent per festival skin, plus success, warning and error.
- **The festival's brand where it counts:** the skin's accent (Beach, Please!'s green triangle, NIBIRU's planets) on the primary action and the brand mark, not on every border and glow.
- **No decoration for its own sake:**
  - plain panels instead of HUD frames with corner brackets;
  - no text glows, no glass blur;
  - shadows only where something floats (menus, dialogs);
  - motion only where it means something (the GLOW it moment, progress, a perk unlocking).
- **Plain copy:** say what things are ("Clipurile mele", "Clip nou", "Gata"), not space metaphors. Romanian, short, sentence case; no all-caps labels.
- **One honest "simulat" badge:** one component, one style, used everywhere something is simulated (CLAUDE.md §4.5), instead of 219 hand-written labels.
- **The 3D universe:** keep it for the moments it serves (sign-in, and the "GLOW it" dive into the core), and use a calm, flat surface on the other screens (Q23).

**Acceptance criteria**

1. **Given** the app, **then** every colour, font size, spacing and radius comes from the design tokens. A check in CI (or a test) finds no raw hex colours or pixel font sizes outside the token file.
2. **Given** the screens of the stage demo (sign-in, Clipurile mele, Clip nou, the studio, the result), **then** they use the shared components (button, input, card, badge, tabs, empty state, the "simulat" badge) and no HUD frames.
3. **Given** a simulated value anywhere, **then** it carries the one "simulat" badge, the same everywhere.
4. **Given** the copy on those screens, **then** it is plain Romanian: no space metaphors, no all-caps labels, no invented-looking numbers (placeholder figures are clearly placeholder or removed).
5. **Given** a phone (390 px) and a desktop (1440 px), **then** every demo screen fits without horizontal scrolling, and touch targets are at least 44 px.
6. **Given** a keyboard or a screen reader, **then** every demo screen can be used, with visible focus and colour contrast at WCAG AA.
7. **Given** reduced motion, **then** only the essential motion remains.

**Edge cases and validation**

- Both festival skins (Beach, Please! and NIBIRU) work with the same tokens.
- Existing tests keep passing; behaviour does not change, only the look.

**Non-functional**

- Performance: fewer effects and no universe behind the plain screens make them lighter on phones; measure the first load before and after.
- Review: before/after screenshots of every demo screen go to the team for a short design review before merging.

**Out of scope:** new features, the staff screens (US-28), Licu's look (US-19), the 3D core's look in the studio, a new logo.

**Dependencies:** none. Coordinate with the open frontend PRs (FE-01, FE-09, FE-10, FE-20): land the tokens and components first, then each screen in its own PR.

---

### US-28 · The staff screens on the same design system

**Story:** As a **festival staff member**, I want the staff screens to be as clear and calm as the fan's, dense where I
work (lists, numbers) and plain everywhere, so that I can review clips and read the dashboard fast.

**Priority:** Should · **Estimate:** 3 (3) · **Tickets:** FE-27

**Acceptance criteria**

1. **Given** the staff screens (the review queue, "Ce funcționează", events and references, perk codes, CHOIR), **then** they use the design tokens and shared components from US-27, with no HUD frames or glows.
2. **Given** lists and tables, **then** they are compact and aligned, with numbers in tabular figures and clear empty, loading and error states.
3. **Given** the dashboard's charts, **then** they use the same palette and keep their values in text (CLAUDE.md §4.5, the "simulat" badge).
4. **Given** a laptop (1280 px) and a phone (390 px), **then** the staff screens work at both.

**Edge cases and validation**

- Behaviour does not change; the existing staff tests keep passing.

**Non-functional**

- Accessibility: keyboard use, visible focus, contrast at WCAG AA.

**Out of scope:** new staff features.

**Dependencies:** US-27 (FE-25's tokens and components).

---

## 4. Backend tickets

### API conventions (apply to every ticket)

- JSON in and out. Times are ISO 8601 with an offset; the server answers in UTC (`Z`).
- **Errors:** `{"detail": "<plain-language message>", "code": "<snake_case>"}`. `detail` stays a string, so today's
  `backend.ts` keeps working, and the frontend maps `code` to Romanian copy. Added in BE-01 (`glow/errors.py`).
- **Auth:** session cookie `glow_session`. A request without a valid session gets `401 not_signed_in`; a fan calling a
  staff endpoint gets `403 forbidden`. Another user's resource answers `404 not_found`, never 403, so its existence is not revealed.
- **Pagination:** `?limit=` (default 20, max 50) and `?before=<cursor>`. The response carries `"next": "<cursor>" | null`.
- **Mocks:** every contract below is copied into `web/src/shared/mocks/` (FE-01) so the frontend can build before the endpoint exists.
- **Migration numbers are reserved per ticket** so parallel work does not clash:

| File | Ticket |
| --- | --- |
| `001_auth.sql` | BE-02 |
| `002_clips.sql` | BE-04 |
| `003_posts.sql` | BE-06 |
| `004_post_stats.sql` | BE-07 |
| `005_tiktok.sql` | BE-08 |
| `006_perks.sql` | BE-09 |
| `007_groups.sql` | BE-10 |
| `008_group_clips.sql` | BE-11 |
| `009_crew_runs.sql` | BE-13 |
| `010_staff.sql` | BE-15 |
| `011_external_posts.sql` | BE-16 |
| `012_events.sql` | BE-17 |
| `013_perk_redemptions.sql` | BE-19 |
| `014_terms.sql` | BE-20 |
| `015_password_resets.sql` | BE-21 |
| `016_choir_runs.sql` | BE-24 |
| `017_echo_params.sql` | BE-27 |

### Definition of Done (common to every backend ticket)

1. The contract is implemented exactly as written. If it had to change, this file was updated first and the frontend owner was told.
2. pytest covers the happy path and every listed error code. `docker compose run --rm glow pytest` passes.
3. Migrations apply on an empty database and on top of the previous one.
4. Checked end to end as CLAUDE.md §11 requires: run it, open the JSON or database rows it wrote, and say in the PR how it was checked.
5. Short docstrings. No secrets in the repo. Passwords and full email addresses never logged.

---

### BE-01 · SQLite database, migration runner and error format

- **Parent:** US-01 · **Assignee:** Razvan Pica · **Estimate:** 2 · **Depends on:** none
- **Description:** GLOW has no database. Add a small SQLite layer (stdlib `sqlite3`, no new dependency) with numbered SQL
  migrations applied at startup, and the shared error format. Every later ticket builds on this.
- **Start from:** `glow/db.py` (new), `glow/migrations/` (new), `glow/errors.py` (new), `glow/api.py` (startup), `glow/doctor.py`, `tests/conftest.py`
- **Contract (Python, no HTTP):**
  - `db.connect()` returns a connection: one per thread, WAL mode, foreign keys on, rows as dicts.
  - `db.migrate()` applies `glow/migrations/NNN_*.sql` that are missing from `schema_migrations`, in order, each in one transaction.
  - `db.transaction()` is a context manager (`BEGIN IMMEDIATE`).
  - The database file defaults to `runs/glow.sqlite3` (`runs/` is already mounted in Docker and git-ignored). The `GLOW_DB` environment variable overrides it, and tests use a temporary file.
  - `ApiError(status, code, detail)` plus a FastAPI exception handler produce the error body above.
- **Subtasks:**
  - [ ] `glow/db.py`: `connect`, `migrate`, `transaction`
  - [ ] `schema_migrations` table and the migrations folder
  - [ ] Run `migrate()` at API startup and via `python -m glow.db migrate`
  - [ ] `glow/errors.py`: `ApiError` + handler; existing 400/413 errors in `api.py` get codes (`bad_type`, `empty_upload`, `unreadable_video`, `needs_audio_and_video`, `too_large`)
  - [ ] Doctor check "database" (writable, migrations up to date)
  - [ ] pytest fixture: a temporary database per test
  - [ ] Tests: migrations apply in order, run twice without changes, and a failing migration rolls back
- **Done when:** a fresh checkout plus `docker compose up` creates the database; `python -m glow.doctor` shows "database OK"; the database file is not committed.

### BE-02 · Email and password sign-up and sign-in, sessions and fan/staff roles

- **Parent:** US-01 · **Assignee:** Razvan Pica · **Estimate:** 3 · **Depends on:** BE-01
- **Description:** accounts with email and password (team decision; replaces the SMS codes), cookie sessions, and two
  roles. Passwords are hashed with scrypt from Python's standard library.
- **Start from:** `glow/auth.py` (new), `glow/users.py` (new CLI), `glow/migrations/001_auth.sql`, `glow/api.py`, `data/common_passwords.txt` (new, a short list of the most common passwords), `tests/test_auth.py` (new)
- **Migration `001_auth.sql`:**
  - `users(id, email UNIQUE (stored lower-case), password_hash, role CHECK IN ('fan','staff') DEFAULT 'fan', display_name, created_at, password_changed_at)`
  - `login_attempts(email, ip, at)`, for the rate limit
  - `sessions(token_hash PK, user_id FK, created_at, expires_at, last_seen_at)`
- **Contract:**

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `POST /api/auth/signup` | `{"email","password","display_name","terms_version"}` (`display_name` optional) | `201 {"user": User}` and `Set-Cookie: glow_session=…; HttpOnly; SameSite=Lax; Path=/; Max-Age=2592000` (`Secure` when `GLOW_HTTPS=1`) | `400 invalid_email`; `400 weak_password` (+ `"reason": "too_short" \| "too_long" \| "too_common"`); `409 email_taken`; `409 not_current_version` (terms) |
  | `POST /api/auth/login` | `{"email","password"}` | `200 {"user": User}` and the same cookie | `401 bad_credentials`; `429 too_many_attempts` (+ `retry_after_s`, `Retry-After` header) |
  | `GET /api/me` | – | `200 {"user": User}` | `401 not_signed_in` |
  | `POST /api/auth/logout` | – | `204`, cookie cleared, session revoked | – |

  - `User = {"id": "u_8f3k2a", "role": "fan" | "staff", "display_name": string | null, "email_masked": "a•••@gmail.com"}`. `terms` is added by BE-20, `tiktok` by BE-08, `active` (staff) by BE-15.
  - Sign-up records the terms acceptance in the same call (BE-20). Until BE-20 lands, `terms_version` is ignored.
  - FastAPI dependencies: `current_user` (401) and `require_staff` (403).
  - CLI: `python -m glow.users add-staff --email ana@… [--name "Ana"]` (asks for a password, or prints a random one to hand over), `list` and `set-password --email …`.
- **Subtasks:**
  - [ ] Migration `001_auth.sql`
  - [ ] Email normalisation and format check; password rules (8–128 characters, not in the common-passwords list)
  - [ ] scrypt hashing with a per-user salt; constant-time comparison; the same error, and similar timing, for an unknown email and a wrong password
  - [ ] Sign-up, login, logout, `GET /api/me`, `current_user` and `require_staff`
  - [ ] Rate limit: 5 failures per email and 20 per IP, per 15 minutes
  - [ ] `glow.users` CLI (`add-staff`, `list`, `set-password`)
  - [ ] Logs show masked emails only
  - [ ] Tests for every status code above
- **Done when:** sign-up, login, logout and the lockout work with `curl` (steps in the PR); the database holds no plain password (checked); cookie flags checked; `grep` of the logs finds no full email address.

### BE-03 · Upload with festival and optional time; only for events with a reference

- **Parent:** US-02 · **Assignee:** Antonio Grosu · **Estimate:** 3 · **Depends on:** BE-17 (events and references in the database). Until BE-17 lands, use the synthetic event from `footage/metadata.json`.
- **Description:** the API takes the festival and an optional recording time, picks the event (night and stage) **that has
  a ready reference**, and passes that event's metadata to the agents. With no reference, the upload is refused (team
  decision Q3). Today there is one hard-wired `footage/metadata.json`.
- **Start from:** `glow/api.py` (`create_run`), `glow/orchestrator.py` (`run`), `glow/events.py` (from BE-17), `glow/agents/sync.py:337`, `glow/agents/pow.py:293` and `:416`, `glow/agents/hook.py:241`, `glow/media.py` (`probe`), `tests/test_api.py`
- **Contract:**

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `POST /api/runs?name=<file>&festival=<id>&recorded_at=<ISO 8601, optional>` | video bytes | `201 {"id", "festival", "event": {"id","name","stage","night"} \| null, "candidates": 1, "recorded_at": "2026-07-10T00:41:00+03:00" \| null, "recorded_at_source": "fan" \| "file" \| null}` | `400 unknown_festival` (detail lists the valid ids); `400 bad_recorded_at` (not ISO, in the future, before 2020); `409 no_reference` (no ready reference for that festival, or for that time); existing upload errors with codes |
  | `GET /api/festivals` | – | `200 {"festivals": [{"id","name","family": "Beach, Please!" \| "NIBIRU","events": [{"id","name","stage","night","starts_at","ends_at","reference": "ready" \| "processing" \| "none"}]}]}` | – |

  - `festival` is optional for one release: a missing value defaults to `beachplease` with a logged warning, so the current frontend keeps working while FE-02 is built.
  - `no_reference` is checked **before** the upload body is stored, so nothing is uploaded for nothing.
  - The SSE stream gets a first step: `{"step": "event", "state": "done", "line": "Beach, Please! · Main Stage · Noaptea 4"}`.
- **Logic:**
  1. With `recorded_at`, pick the festival's event whose `[starts_at − 1 h, ends_at + 1 h]` contains it. If that event has no ready reference, or the reference does not cover the time: `409 no_reference`.
  2. Without `recorded_at`, use the file's own `creation_time` (ffprobe format tags). Location tags are ignored.
  3. With no time at all, try the festival's events with a ready reference (at most 8, newest first) until SYNC is `ok`. If there are none: `409 no_reference`.
  4. The agents get the event's metadata file from `events.metadata_for(event)` (BE-17), which has the same shape as `footage/metadata.json`.
- **Subtasks:**
  - [ ] Resolve the event from festival + time, among events with a ready reference
  - [ ] Read `creation_time` in `glow/media.py`
  - [ ] Parameters, validation and `409 no_reference` in `create_run`, checked before the body is stored
  - [ ] `GET /api/festivals`, with each event's reference status
  - [ ] `orchestrator.run(..., metadata_path=…)` passed to SYNC, POW and HOOK; the SSE `event` step; try several candidates
  - [ ] POW's logo festival comes from `festival_id`, not from guessing on the event name (`pow.py:293`)
  - [ ] `glow.json` records festival, event, `recorded_at` and its source
  - [ ] Tests: each resolution path, `no_reference` before upload, each error
- **Done when:** `fan_01` with `festival=beachplease` and no time gives the same edit as today and passes every `glow.verify` check; with a matching `recorded_at` the SSE names the event; `festival=galaxia` (no reference) answers 409 before any upload is stored.

### BE-04 · Keep runs as clips owned by their user, and survive restarts

- **Parent:** US-03 · **Assignee:** Antonio Grosu · **Estimate:** 3 · **Depends on:** BE-01, BE-02, BE-03
- **Description:** replace the in-memory `runs` dict with a `clips` table. Every run belongs to the signed-in user, its
  events are stored, and unfinished runs restart after a server restart.
- **Start from:** `glow/api.py` (`Run`, `runs`, `process`, `find_run`, `run_events`, `run_file`), `glow/clips.py` (new), `glow/migrations/002_clips.sql`, `tests/test_api.py`
- **Migration `002_clips.sql`:** `clips` with these columns, and an index on `(user_id, created_at DESC)`:
  - identity: `id` (the run id), `user_id`, `kind` (default `'solo'`), `original_name`, `run_dir`;
  - context from BE-03: `festival`, `event_id`, `recorded_at`, `recorded_at_source`, and `context` JSON (the upload's answer without the id, so a restarted run and BE-05's `event` need no new lookup);
  - state: `status` (`queued` / `processing` / `finished` / `failed`), `ok`, `error`, `problems` JSON, `failed_checks` JSON, `events` JSON;
  - results: `duration_s`, `sync` JSON, `hook_caption`, `edit_features` JSON (filled by BE-14);
  - times: `created_at`, `started_at`, `finished_at`.
- **Contract changes:**

  | Method · path | Change |
  | --- | --- |
  | `POST /api/runs` | Now needs sign-in (`401 not_signed_in`). `429 too_many_in_progress` when the user already has 3 clips queued or processing. Response as in BE-03. |
  | `GET /api/runs/{id}/events` | Same stream, read from the database, so it works after a restart. Owner only, otherwise `404 not_found` (staff access comes in BE-15, crew members in BE-13). |
  | `GET /api/runs/{id}/files/{name}` | Owner only (`404`). |
  | `POST /api/runs/{id}/retry` (new) | `202 {"id"}` re-queues a failed clip with the same upload; `409 not_failed`. |
- **Subtasks:**
  - [ ] Migration and `glow/clips.py` (create, update status, append event, get)
  - [ ] `create_run` writes the row; `process` updates it and appends every event
  - [ ] Events and files endpoints read from the database and check the owner
  - [ ] At startup, re-queue `queued` and `processing` clips in creation order (their uploads are on disk)
  - [ ] Retry endpoint and the 3-in-progress limit
  - [ ] The worker thread uses its own database connection
  - [ ] Tests: ownership, limit, retry, restart recovery (simulated)
- **Done when:** the API is stopped and started mid-run by hand and the clip still finishes (described in the PR); one user cannot read another's run; the web app's upload still works once signed in.

### BE-05 · List, detail and download my clips

- **Parent:** US-03 · **Assignee:** Antonio Grosu · **Estimate:** 2 · **Depends on:** BE-04
- **Description:** endpoints for "Clipurile mele", a proper download, the original video for the "before" player, and a poster image.
- **Start from:** `glow/api.py`, `glow/clips.py`, `glow/media.py` (poster frame), `tests/test_api.py`
- **Contract:**

  | Method · path | Success | Errors |
  | --- | --- | --- |
  | `GET /api/clips?limit=20&before=<cursor>` | `200 {"clips": [ClipSummary], "next": cursor \| null}`, newest first | `401` |
  | `GET /api/clips/{id}` | `200 ClipSummary + {"lines": [...], "problems": [...], "failed_checks": [...], "seconds": {...}}` | `404 not_found` |
  | `GET /api/clips/{id}/download` | `200 video/mp4`, `Content-Disposition: attachment; filename="GLOW_BeachPlease_2026-07-10_0041.mp4"` | `404`; `409 not_finished` |
  | `GET /api/clips/{id}/original` | the uploaded video (supports HTTP Range) | `404` |
  | `GET /api/clips/{id}/poster.jpg` | JPEG of the HOOK moment (else the frame at 1 s), written when the run finishes | `404` until finished |

  `ClipSummary` fields:
  - identity and context: `id`, `kind` (`solo` / `crew`), `original_name`, `festival`, `event` (`{id, name, stage, night}` or `null`), `recorded_at`;
  - state: `status`, `ok`, `error`, `created_at`, `finished_at`, `duration_s`;
  - results: `sync` (`{status, artist, song, section}` or `null`), `caption` (string or `null`);
  - URLs: `poster_url`, `before_url` (`/api/clips/{id}/original`), `after_url` (`/api/runs/{id}/files/final.mp4` or `null`), `download_url` (or `null`);
  - filled later: `posts` (`[]` until BE-06).
- **Subtasks:**
  - [ ] List with cursor pagination
  - [ ] Detail (report lines from `glow.json`)
  - [ ] Download with a readable filename
  - [ ] Original video; confirm that range requests work with the pinned Starlette and add them if not
  - [ ] Poster written at the end of a run
  - [ ] Tests: ownership, pagination, `409 not_finished`
- **Done when:** the list is checked against the database; the downloaded file plays and has the right name; seeking works in Chrome.

### BE-06 · Link a TikTok post to a clip (checked with oEmbed)

- **Parent:** US-04 · **Assignee:** Razvan Pica · **Estimate:** 3 · **Depends on:** BE-04, BE-05
- **Description:** a fan attaches the TikTok post made from a clip. GLOW extracts the link, resolves short links, and
  checks with TikTok's public oEmbed endpoint that the video exists and is public.
- **Start from:** `glow/posts.py` (new), `glow/api.py`, `glow/migrations/003_posts.sql`, `tests/test_posts.py` (new)
- **Migration `003_posts.sql`:** `clip_posts(id, clip_id FK, user_id FK, platform DEFAULT 'tiktok', url, video_id, author_name, author_url, title, thumbnail_url, verified DEFAULT 0, status ('active' | 'gone'), linked_at, UNIQUE(platform, video_id), UNIQUE(clip_id, platform))`
- **Contract:**

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `POST /api/clips/{id}/posts` | `{"url": "<pasted text with a TikTok link>"}` | `201 Post` | `400 not_a_tiktok_video`; `404 not_found`; `409 clip_not_finished`; `409 already_linked`; `422 tiktok_video_unavailable`; `504 tiktok_unreachable` |
  | `DELETE /api/clips/{id}/posts/{post_id}` | – | `204` | `404` |
  | `GET /api/clips`, `GET /api/clips/{id}` | – | `posts: [Post]` filled | – |

  `Post = {"id", "platform": "tiktok", "url": "https://www.tiktok.com/@user/video/7312345678901234567", "video_id", "author_name", "title", "thumbnail_url", "verified": false, "status": "active", "linked_at"}`
- **Logic:**
  - Extract the first URL from the text. Only `tiktok.com`, `www.`, `m.`, `vm.` and `vt.` hosts are accepted.
  - Short links are resolved by following at most 3 redirects that stay on `tiktok.com`, with a 5 s timeout (SSRF guard).
  - The link is stored in canonical form, and the video is checked with `GET https://www.tiktok.com/oembed?url=<canonical>` (stdlib `urllib`, no new dependency).
  - After a link: call `stats.refresh_post` (BE-07) and `perks.evaluate` (BE-09) once those exist.
- **Subtasks:**
  - [ ] Migration
  - [ ] URL extraction and canonical form (unit tests with real link shapes)
  - [ ] Short-link resolution with the host allowlist
  - [ ] oEmbed check and error mapping
  - [ ] Endpoints; `posts` in the clip responses
  - [ ] Tests with a fake oEmbed function (no network in tests)
- **Done when:** a real public TikTok link and a short link are linked from `curl` (shown in the PR); a private or removed video gives 422.

### BE-07 · Post stats: snapshots, refresh job, simulated provider

- **Parent:** US-05 · **Assignee:** Razvan Pica · **Estimate:** 3 · **Depends on:** BE-06
- **Description:** store stats snapshots per post, refresh them in the background, and serve them. A labelled simulated
  provider makes the feature work before TikTok access exists (A10); BE-08 adds the real provider behind the same interface.
- **Start from:** `glow/stats.py` (new), `glow/api.py` (startup task), `glow/migrations/004_post_stats.sql`, `tests/test_stats.py` (new)
- **Migration `004_post_stats.sql`:**
  - `post_stats(post_id FK, fetched_at, views, likes, comments, shares, source ('tiktok' | 'simulated'), PRIMARY KEY(post_id, fetched_at))`
  - `clip_posts` gains `last_refresh_at` and `last_error`.
- **Providers:**
  - Interface: `fetch(posts) -> {post_id: Snapshot | Gone | Error}`.
  - `SimulatedProvider`: a deterministic growth curve seeded by `video_id`. Likes, comments and shares are plausible fractions of views. Every snapshot has `source: "simulated"`. It is on when `GLOW_STATS_SIMULATED=1`.
  - Per post: TikTok when the owner is connected and the post is verified (BE-08); otherwise simulated if enabled; otherwise none.
- **Contract:**

  | Method · path | Success | Errors |
  | --- | --- | --- |
  | `GET /api/clips/{id}/posts/{post_id}/stats` | `200 {"source": "tiktok" \| "simulated" \| null, "latest": {"fetched_at","views","likes","comments","shares"} \| null, "history": [...] (≤ 200, oldest first), "last_error": string \| null, "next_refresh_at"}` | `404` |
  | `POST /api/clips/{id}/posts/{post_id}/refresh` | `200` (same body) | `404`; `429 refresh_too_soon` (+ `retry_after_s`) |
  | `GET /api/me/stats` | `200 {"posts": 3, "views": 128400, "likes", "comments", "shares": 3920, "simulated": true}` | `401` |
- **Job:**
  - An asyncio task started with the API runs every 15 min, for active posts linked in the last 30 days, in batches of 20.
  - It never runs on the editing worker.
  - A post's first snapshot is fetched at link time.
  - After each refresh it calls `perks.evaluate` (BE-09) once that exists.
  - It never deletes snapshots: stats history is kept indefinitely (team decision Q12).
- **Subtasks:**
  - [ ] Migration
  - [ ] Provider interface and the simulated provider
  - [ ] Refresh job, first snapshot on link, manual refresh with its rate limit
  - [ ] Endpoints and `/api/me/stats`
  - [ ] Tests: deterministic simulated values, rate limit, the job skips old posts
- **Done when:** a linked post gets snapshots every 15 min (checked in the database over an hour, or with a shortened interval); every simulated value is marked `simulated`.

### BE-08 · TikTok connect (Login Kit) and the Display API stats provider

- **Parent:** US-06 · **Assignee:** Razvan Pica · **Estimate:** 5 · **Depends on:** BE-07; external: TikTok developer app, HTTPS domain (Q5, Q13)
- **Description:** OAuth with TikTok so that GLOW can read the fan's own videos. Posts found on the fan's account become
  verified, and their stats become real.
- **Start from:** `glow/tiktok.py` (new), `glow/stats.py`, `glow/api.py`, `glow/migrations/005_tiktok.sql`, `requirements.txt` (pin `cryptography` for token encryption), `tests/test_tiktok.py` (new)
- **Setup first:** the TikTok developer app, sandbox and secrets, step by step: [`docs/tiktok-app-setup.md`](../tiktok-app-setup.md).
- **Confirmed in TikTok's docs (2026-12-12):**
  - `POST https://open.tiktokapis.com/v2/video/query/`, scope `video.list`, at most 20 video ids per request (`filters.video_ids`).
  - Stats fields: `view_count` (int64), `like_count`, `comment_count`, `share_count` (int32).
  - Redirect URIs: absolute `https`, static (no query string, no fragment), at most 10.
  - Sandbox: up to 10 target TikTok accounts, no app review needed, URL verification only for the Content Posting API (not used).
  - Still to read: access and refresh token lifetimes (TikTok's "Manage User Access Tokens" page).
- **Migration `005_tiktok.sql`:**
  - `tiktok_accounts(user_id PK, open_id UNIQUE, display_name, access_token_enc, refresh_token_enc, expires_at, refresh_expires_at, scope, status ('ok' | 'expired'), connected_at)`
  - `oauth_states(state PK, user_id, created_at)`
- **Contract:**

  | Method · path | Success | Errors |
  | --- | --- | --- |
  | `GET /api/tiktok/connect` | `302` to `https://www.tiktok.com/v2/auth/authorize/?client_key=…&scope=user.info.basic,video.list&response_type=code&redirect_uri=…&state=…` | `401`; `503 tiktok_not_configured` |
  | `GET /api/tiktok/callback?code=…&state=…` | `302 /#/clips?tiktok=connected`, or `?tiktok=cancelled`, or `?tiktok=error&reason=state_mismatch \| already_connected_elsewhere \| missing_scope \| token_exchange_failed` | – |
  | `DELETE /api/tiktok` | `204`: revoked at TikTok, tokens deleted, posts back to `verified: false` | `401` |
  | `GET /api/me` | adds `"tiktok": {"available": bool, "connected": bool, "display_name": string \| null, "status": "ok" \| "expired" \| null}` | – |
- **Demo mode (until the real connect, team decision 2026-12-12):** a fan connected to the demo account sees
  DEMO-labelled data only, through two flags computed at answer time and never stored: a Post's `demo_verified`
  ("verificat · DEMO") and the stats' `demo_tiktok` ("TikTok · DEMO", the same simulated numbers). `verified` and
  each snapshot's `source` stay the truth, so perks, staff and ECHO never count demo data as real.
- **Provider:**
  - Calls `POST …/v2/video/query/?fields=id,view_count,like_count,comment_count,share_count` with `{"filters": {"video_ids": [≤ 20]}}`.
  - Returned ids become verified, with a `tiktok` snapshot. Ids that are missing stay unverified, with a reason.
  - Tokens are refreshed before they expire. A 401 marks the account `expired`.
- **Secrets:** `TIKTOK_CLIENT_KEY`, `TIKTOK_CLIENT_SECRET` and `GLOW_SECRET` (token encryption key) come from the server's git-ignored env file. They are never committed and never logged.
- **Subtasks:**
  - [ ] Set up the TikTok app and sandbox with the team's accounts ([`docs/tiktok-app-setup.md`](../tiktok-app-setup.md)); read the token lifetimes
  - [ ] Migration and encrypted token storage
  - [ ] Connect and callback with `state` (CSRF), error redirects
  - [ ] Token refresh, disconnect and revoke
  - [ ] `TikTokProvider` in `glow/stats.py`; ownership marks `verified`
  - [ ] `/api/me` `tiktok` block
  - [ ] Tests with a fake TikTok server
- **Done when:** a team member's sandbox TikTok account connects, a real post becomes verified and shows real numbers; disconnect removes the tokens from the database.

### BE-09 · Perks: catalogue, trusted unlock rules, digital perks, wallet

- **Parent:** US-07 · **Assignee:** Razvan Pica · **Estimate:** 5 · **Depends on:** BE-06, BE-07 (BE-13 and BE-15 for `crew_edit` and `staff_pick`)
- **Description:** perks defined per festival in a file, of two kinds (digital and festival), unlocked once per fan by rules
  GLOW can trust (US-07's catalogue). Digital perks are applied automatically. Posts made without GLOW never count.
- **Start from:** `glow/perks.py` (new), `data/perks.json` (new), `glow/migrations/006_perks.sql`, `glow/api.py` (the worker queue, for the priority lane), `glow/clips.py`, `tests/test_perks.py` (new)
- **Catalogue `data/perks.json`** (example entries):

  ```json
  [{"id": "bp-badge", "festival": "beachplease", "kind": "digital", "effect": "badge", "title": "Creator Beach, Please! 2027", "rule": {"type": "first_post"}},
   {"id": "bp-priority", "festival": "beachplease", "kind": "digital", "effect": "priority_lane", "rule": {"type": "first_post"}},
   {"id": "bp-picked", "festival": "beachplease", "kind": "digital", "effect": "staff_pick_credit", "rule": {"type": "staff_pick"}},
   {"id": "bp-charge", "festival": "beachplease", "kind": "festival", "title": "Încărcare gratuită a telefonului", "rule": {"type": "first_post"}, "placeholder": true},
   {"id": "bp-merch", "festival": "beachplease", "kind": "festival", "rule": {"type": "nights", "nights": 3}, "placeholder": true},
   {"id": "bp-earlybird", "festival": "beachplease", "kind": "festival", "rule": {"type": "views_at_least", "views": 50000}, "placeholder": true}]
  ```

  Festival perks stay `placeholder: true`, which makes them DEMO, until the festival approves them (Q8b).
- **Migration `006_perks.sql`:**
  - `user_perks(user_id, perk_id, source_clip_id, source_post_id, unlocked_at, code, demo, PRIMARY KEY(user_id, perk_id))`; `code` is set for festival perks only.
  - `users` gains `priority_until`.
- **Contract:**

  | Method · path | Success | Errors |
  | --- | --- | --- |
  | `GET /api/me/perks` | `200 {"unlocked": [{"perk_id","festival","kind": "digital" \| "festival","effect": "badge" \| "priority_lane" \| "staff_pick_credit" \| null,"title","description","code": "K7Q29MZD" \| null,"demo": bool,"used_at": null,"unlocked_at","from_clip_id"}], "locked": [{"perk_id","festival","kind","title","description","rule","progress": {"current": 2, "target": 3, "unit": "nights" \| "views"} \| null}]}` | `401` |
  | `GET /api/me` | adds `"badges": [{"perk_id","title"}]` | – |

- **Rules:**

  | Rule | Unlocks when |
  | --- | --- |
  | `first_post` | the fan links their first post of a GLOW clip from that festival; posts made without GLOW never count |
  | `staff_pick` | a staff member approves one of the fan's clips (BE-15) |
  | `crew_edit` | the fan's crew finishes a combined edit with the fan's own video in it (BE-13); crew edits never count for `nights` |
  | `nights` | GLOW has finished edits from N distinct event nights of the festival |
  | `views_at_least` | a linked post's latest snapshot reaches N views. It is real only if the snapshot's source is TikTok and the post is verified; otherwise `demo = true` |

  `perks.evaluate(user_id, reason)` runs after a link (BE-06), a stats refresh (BE-07), a staff approval (BE-15), a crew
  edit (BE-13) and any finished edit (for `nights`). It is idempotent (`INSERT OR IGNORE`).
- **Priority lane:** the worker queue gets two levels. Jobs of fans whose `priority_until` is in the future go first, but at least every second job the worker starts is a normal one.
- **Subtasks:**
  - [ ] Catalogue loader with validation (kinds, effects, rules)
  - [ ] Migration
  - [ ] The five rules, idempotent, posts made without GLOW excluded
  - [ ] Codes for festival perks; demo flag (simulated stats or placeholder perk)
  - [ ] Digital effects: badges in `/api/me`, the priority lane in the worker queue (with its fairness rule), the staff-pick credit flag on the clip
  - [ ] Hooks from BE-06, BE-07, BE-13, BE-15 and the end of a run
  - [ ] Endpoint
  - [ ] Tests: each rule, unlocks once under concurrent calls, demo flag, queue fairness
- **Done when:**
  - Linking a first post unlocks the badge and the priority lane, and that fan's next upload starts before a normal one queued earlier.
  - A staff approval unlocks the staff-pick perk.
  - A simulated views threshold unlocks a perk marked `demo`.

### BE-10 · Crews: create, invite code, join, leave

- **Parent:** US-08 · **Assignee:** Razvan Pica · **Estimate:** 2 · **Depends on:** BE-02
- **Description:** groups of friends with an invite code, up to 8 members (A7).
- **Start from:** `glow/groups.py` (new), `glow/api.py`, `glow/migrations/007_groups.sql`, `tests/test_groups.py` (new)
- **Migration `007_groups.sql`:**
  - `groups(id, name, festival, owner_id FK, invite_code UNIQUE, created_at)`
  - `group_members(group_id FK, user_id FK, joined_at, PRIMARY KEY(group_id, user_id))`
- **Contract:**

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `POST /api/groups` | `{"name": "Gașca de la gard", "festival": "beachplease"}` | `201 Group` | `400 bad_name`; `400 unknown_festival` |
  | `GET /api/groups` | – | `200 {"groups": [Group]}` (mine) | `401` |
  | `GET /api/groups/{id}` | – | `200 Group` | `404 not_found` (not a member) |
  | `GET /api/groups/invite/{code}` | – | `200 {"name","festival","member_count","is_member"}` | `404 bad_invite` |
  | `POST /api/groups/join` | `{"invite_code": "k7q2-9mzd"}` | `200 Group` | `404 bad_invite`; `409 already_member` (+ `group_id`); `409 group_full` |
  | `DELETE /api/groups/{id}/members/me` | – | `204` | `404` |

  `Group = {"id", "name", "festival", "owner_id", "invite_code": "K7Q2-9MZD", "invite_url": "/#/join/K7Q29MZD", "members": [{"user_id", "display_name", "is_owner", "joined_at"}], "member_limit": 8, "created_at"}`.
  A member without a display name is shown as "Fan #<last 4 of id>", never with an email address.
- **Subtasks:**
  - [ ] Migration
  - [ ] Create, with an invite code of 8 characters from `ABCDEFGHJKMNPQRSTUVWXYZ23456789`
  - [ ] Invite preview and join (member count checked inside `BEGIN IMMEDIATE`)
  - [ ] Leave: ownership passes to the longest-standing member; the last member leaving deletes the crew and its clips (files too, once BE-11 exists)
  - [ ] Tests, including two joins racing for the last place
- **Done when:** two test users create and join a crew through `curl`; the race test passes.

### BE-11 · Crew videos: upload, SYNC on arrival, shared timeline

- **Parent:** US-09 · **Assignee:** Antonio Grosu · **Estimate:** 3 · **Depends on:** BE-03, BE-04, BE-10
- **Description:** members drop raw videos into a crew. Each is synced to the concert on arrival, and the crew gets a
  timeline showing where the clips overlap.
- **Start from:** `glow/groups.py`, `glow/api.py` (`save_upload`, `check_video`, worker), `glow/agents/sync.py`, `glow/events.py`, `glow/migrations/008_group_clips.sql`, `tests/test_group_clips.py` (new)
- **Migration `008_group_clips.sql`:** `group_clips(id, group_id FK, user_id FK, original_name, path, sha256, duration_s, recorded_at, recorded_at_source ('fan' | 'file'), status ('waiting' | 'syncing' | 'placed' | 'not_placed' | 'failed'), sync JSON, event_id, master_start_s, master_end_s, added_at, UNIQUE(group_id, sha256))`
  - `recorded_at_source` says where `recorded_at` came from: the fan's `recorded_at` parameter (`fan`) or the file's own creation time (`file`). BE-03 treats them differently (a fan's time may refuse with `no_reference`, a file's never does), so SYNC resolves the events again with the same rule.
- **Contract:**

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `POST /api/groups/{id}/clips?name=<file>&recorded_at=<optional>` | video bytes | `201 GroupClip` | the upload errors from `/api/runs`, including `409 no_reference` (same rule as BE-03); `404`; `409 duplicate_clip`; `409 group_clip_limit` (20); `429 too_many_in_progress` (the fan already has 5 crew videos `waiting` or `syncing`, every crew counted) |
  | `GET /api/groups/{id}/timeline` | – | `200 {"clips": [GroupClip], "overlaps": [{"start_s","end_s","clip_ids"}], "can_combine": bool, "why_not": string \| null, "why_not_code": string \| null, "edits": []}` | `404` |
  | `GET /api/groups/{id}/clips/{clip_id}/video` and `/poster.jpg` | – | video (Range) / JPEG | `404` |
  | `DELETE /api/groups/{id}/clips/{clip_id}` | – | `204` | `403 not_yours`; `404` |

  `GroupClip = {"id", "user": {"user_id","display_name"}, "original_name", "duration_s", "status", "sync": {"status","confidence","artist","song","section"} | null, "master_start_s", "master_end_s", "poster_url", "video_url", "added_at", "mine": bool}`.
  `edits` is filled by BE-13. A `not_placed` clip's `sync` shows no artist, song or section (they are SYNC's guesses; `sync.json` keeps them).
  `why_not_code` is the stable code (`need_two_videos`, `none_placed`, `one_placed`, `different_events`, `overlap_too_short`; null when `can_combine`); `why_not` says the same in English.
- **Logic:**
  - The upload is saved with the same checks as `/api/runs`.
  - SYNC is queued on the crew videos' own worker (one clip at a time, beside the solo edits' worker) with BE-03's event resolution, using the crew's festival and `recorded_at`. Every candidate event is tried, newest first; one whose SYNC raises is skipped. A fan has at most 5 crew videos `waiting` or `syncing` (`429 too_many_in_progress`), so one fan cannot fill the queue.
  - `sync.json` is written to `runs/web/groups/<group_id>/<clip_id>/`.
  - An overlap is a stretch covered by 2 or more placed clips.
  - `can_combine` is true only when CREW will not refuse on the beat. CREW plays one clip's sound as the soundtrack, from a beat to a beat, where a friend records too, and needs 3 s of that. For every clip CREW might choose as the soundtrack (the longest stretch with a friend; ties all count), the window is worked out as CREW does (`crew.choose_window` on the beat grid of the reference over that clip, kept when SYNC places it), with the clip's length as CREW measures it (its picture). It must last at least 3 s. A clip whose grid is missing needs 3 s plus 2 beats of overlap, or 4 s when the tempo is unknown too. Two copies of one member's video (same start and length within a frame) count as one angle.
- **Subtasks:**
  - [ ] Migration
  - [ ] Upload into a crew (duplicate check by sha256, limit of 20)
  - [ ] SYNC job on the worker; status updates
  - [ ] Overlap computation and `can_combine` / `why_not`
  - [ ] Video, poster and delete endpoints
  - [ ] Tests with the synthetic phones: `fan_01` + `fan_02` overlap, an unrelated clip is `not_placed`
- **Done when:** dropping `fan_01`…`fan_04` gives overlaps that match `footage/ground_truth.json` phone offsets within 1 ms.

### BE-12 · CREW agent: one multi-angle edit from friends' synced clips

- **Parent:** US-10 · **Assignee:** Antonio Grosu · **Estimate:** 5 · **Depends on:** BE-11 (works from the CLI before that)
- **Description:** implement `glow/agents/crew.py`, today a stub. It cuts between friends' angles on the beat, over one
  member's continuous soundtrack, then hands over to HOOK, the validator, the renderer and verify. Explainable rules, like POW.
- **Start from:** `glow/agents/crew.py` (stub), `glow/agents/pow.py` (window, beat grid, shots), `glow/music.py`, `glow/look.py`, `glow/agents/hook.py` (`plan` input), `glow/orchestrator.py`, `glow/edl.py` (`apply_mix_plan`), `style/beachplease_style.md` §4, `tests/test_crew.py` (new), `footage/fans/fan_01…06.mp4`
- **Contract (Python):**
  - `crew.run(clips, syncs, sents, run_dir, metadata_path) -> dict` writes `runs/<run_id>/crew.json` (+ `crew.png`):
    `{"agent": "CREW", "clips": [{"clip", "master_offset_s", "usable_s", "used", "why_not"}], "soundtrack": "fan:<clip>", "window": {"master_start_s", "master_end_s"}, "shots": [{"source", "master_in_s", "master_out_s", "beats": [i, j], "reason"}], "angles_used": 3, "seconds", "_edl": {EDL v1}}`
  - `orchestrator.run_crew(clips, run_dir, on_step, metadata_path)` runs SYNC and SENT on each clip, then CREW, HOOK, validate, render and verify, with the same report and `on_step` events as `run()`.
  - CLI: `python -m glow.agents.crew footage/fans/fan_01.mp4 footage/fans/fan_02.mp4 [--run runs/x]`
- **Rules (v1):**
  - Only clips with SYNC `ok` are used.
  - The soundtrack is the clip that covers the longest stretch of the overlap (A9). The window is the longest stretch where the soundtrack is recording and at least 2 angles exist; it runs from beat to beat and is capped at `max_duration_s`.
  - Shots are whole beats, 2–4 beats each (style guide §4), alternating angles. No frame that LOOK marks unusable is ever shown.
  - At the soundtrack fan's SENT peaks, the picture stays on that fan's own angle when it is usable, because their emotion is the spine.
  - EDL v1 with every source `kind: fan`, `audio.source` set to the soundtrack, and SENT's near-sound mix plan for that fan (`apply_mix_plan`). Every segment has a reason.
  - No official cameras in v1 (Q9).
- **Subtasks:**
  - [ ] Window and soundtrack choice
  - [ ] Shot plan on the beat grid with LOOK and SENT
  - [ ] EDL and `crew.json` + debug plot
  - [ ] HOOK on the CREW edit (adapt the input HOOK expects from POW)
  - [ ] `orchestrator.run_crew` and the CLI
  - [ ] Tests on the synthetic phones
- **Done when:**
  - For `fan_01`+`fan_02` and for `fan_01`…`fan_04`, the EDL validates and every `glow.verify` check passes.
  - Cuts fall on the beat grid within 1 frame.
  - `fan_01`'s blocked view (14.40–14.93 s) is never shown.
  - Every render was watched and listened to (CLAUDE.md §11).

### BE-13 · Crew runs through the API

- **Parent:** US-10 · **Assignee:** Antonio Grosu · **Estimate:** 1 · **Depends on:** BE-12
- **Description:** start a crew edit from the app. It reuses the clips table, the queue, the SSE stream and the files endpoint.
- **Start from:** `glow/api.py`, `glow/clips.py`, `glow/migrations/009_crew_runs.sql`, `tests/test_group_clips.py`
- **Migration `009_crew_runs.sql`:** `clips` gains `group_id` (nullable FK, `ON DELETE SET NULL`: when the last member
  leaves, the crew's edits stay with their renders, posts and stats, unreadable and in no list, and lose their raw
  videos) and `error_code` (nullable). Crew edits have `kind = 'crew'`.
- **Contract:**

  | Method · path | Success | Errors |
  | --- | --- | --- |
  | `POST /api/groups/{id}/runs` | `201 {"id": "<clip id>"}` | `403 terms_not_accepted`; `404`; `409 crew_run_in_progress` (+ `id`); `409 cannot_combine` (+ `why_not`, `why_not_code`) |
  | `GET /api/runs/{id}/events`, `/files/{name}`, `GET /api/clips/{id}`, `/download`, `/original`, `/poster.jpg` | allowed for every current member of the crew, and for the staff member it is assigned to (BE-15) | `404` for others |
  | `POST /api/runs/{id}/retry` | `202`, any current member | `404`; `409 not_failed`; `409 crew_run_in_progress` (+ `id`) |
  | `GET /api/groups/{id}/timeline` | `edits`: crew `ClipSummary` items, newest first | – |

  A crew `ClipSummary` is a `ClipSummary` plus `started_by_me` and `error_code` (`cannot_combine` when CREW refused the
  videos during the run: offer to add videos, not a retry). Crew edits are not in `GET /api/clips`. A member who
  removes their video or leaves takes their raw video out of the crew's ended edits (and out of a queued edit, when it
  starts); the rendered edit stays, and `/original` plays a video still there (else `404`). The TikTok post of a crew
  edit is linked by any current member and unlinked only by the member who linked it. `crew_edit` and `staff_pick`
  count for the members whose video is in the final edit (`context.crew.used`).
- **Subtasks:**
  - [ ] Migration
  - [ ] Endpoint queues `orchestrator.run_crew` with the crew's placed clips
  - [ ] Member access on events, files and download
  - [ ] `edits` in the timeline
  - [ ] Tests
- **Done when:** a crew edit started with `curl` streams events, and every member can download it.

### BE-14 · ECHO: edit features per clip, simulated dataset, insights endpoint

- **Parent:** US-11 · **Assignee:** Antonio Grosu · **Estimate:** 3 · **Depends on:** BE-04 (BE-07 for real data)
- **Description:** describe every edit with a few features, build the labelled simulated dataset, and serve medians per
  feature to staff. This is the data side of the ECHO panel. The learning loop is out of scope.
- **Start from:** `glow/agents/echo.py` (stub), `data/echo_mock.csv` (header only), `scripts/make_echo_mock.py` (new), `glow/edl.py` (`compute_metrics`), `glow/agents/hook.py` (`hook.json`), `glow/api.py`, `tests/test_echo.py` (new)
- **Edit features:** `echo.edit_features(edl, hook) -> dict` is stored in `clips.edit_features` when a run finishes, and backfilled for finished clips from their run folders:
  - `hook_type`: `scream_drop` / `scream` / `singing_chorus` / `singing` / `cheering` / `none`, and `caption_template`;
  - `duration_s`, with `duration_bucket`: `≤15 s` / `15–30 s` / `30–60 s` / `> 60 s`;
  - `avg_shot_s`, with `cut_len_bucket`: `< 1 s` / `1–2 s` / `2–4 s` / `> 4 s`;
  - `official_ratio`, with `official_bucket`: `0%` / `1–20%` / `21–40%`;
  - `slow_motion` and `cuts`.
- **Simulated dataset:**
  - `python scripts/make_echo_mock.py --rows 600 --seed 7` fills `data/echo_mock.csv`, keeping the existing header and adding `duration_s` and `slow_motion`. Every row has `simulated=1`.
  - The effects built into the generator are invented. The top of the script documents them, and the data is always presented as simulated.
- **Contract:**

  | Method · path | Success | Errors |
  | --- | --- | --- |
  | `GET /api/staff/insights/edits?source=real\|simulated&festival=<id>` | see below | `401`; `403 forbidden` |

  ```json
  {"source": "simulated", "simulated": true, "festival": null, "n_clips": 600, "min_n": 5,
   "overall": {"median_views": 31200, "median_shares": 410},
   "dimensions": [{"key": "hook_type", "label": "Deschiderea",
     "groups": [{"value": "scream_drop", "label": "țipătul de la drop", "n": 143, "median_views": 44300,
                 "median_shares": 590, "vs_overall": 1.42, "low_sample": false}]}],
   "headline": {"dimension": "hook_type", "value": "scream_drop", "vs_overall": 1.42}}
  ```

  - `real` = finished clips with at least one post whose latest snapshot has source `tiktok`. Simulated stats never count as real.
  - No completion rate anywhere (team decision Q7). The generator leaves the existing `completion_rate` column of `data/echo_mock.csv` empty.
  - `headline` is the group with the largest `vs_overall` among those with `n ≥ min_n`, or `null`.
- **Subtasks:**
  - [ ] `edit_features` plus storing at finish plus backfill
  - [ ] Generator script and the committed CSV
  - [ ] Aggregation (medians, `low_sample`, headline)
  - [ ] Staff-only endpoint
  - [ ] Tests: features for `fan_01`'s run match its EDL; aggregation on a small fixed CSV
- **Done when:** the endpoint's numbers for the simulated source are checked by hand against the CSV for one dimension; `fan_01`'s features match `edit.edl.json` and `hook.json`.

### BE-15 · Staff: even auto-assignment of GLOW clips, review queue

- **Parent:** US-12 · **Assignee:** Antonio Grosu · **Estimate:** 3 · **Depends on:** BE-02, BE-05, BE-20
- **Description:** every finished, checked GLOW edit is assigned at once to the active staff member with the fewest clips
  left to review. Team decision Q10: the terms allow the festival to use any GLOW video, and each employee gets an equal
  share. Staff review their own queue.
- **Start from:** `glow/api.py` (`process`, at the end of a run), `glow/clips.py`, `glow/assign.py` (new), `glow/users.py` (CLI), `glow/migrations/010_staff.sql`, `tests/test_staff.py` (new)
- **Migration `010_staff.sql`:**
  - `users` gains `active` (for staff, default 1) and `last_assigned_at`.
  - `clips` gains `assigned_to` (FK users), `assigned_at`, `review_status` (`DEFAULT 'new' CHECK IN ('new','approved','rejected')`), `review_note`, `reviewed_by`, `reviewed_at`.
- **Assignment rule:**
  - **When:** a run finishes with `ok`, and its owner accepted a terms version with the usage clause (BE-20).
  - **Who:** the active staff member with the fewest `new` clips; on a tie, the oldest `last_assigned_at`. This runs inside `BEGIN IMMEDIATE`.
  - **Nobody active:** the clip stays unassigned until someone is activated.
  - **Deactivation:** that person's `new` clips are reassigned one by one with the same rule.
  - **Crew edits** count as one clip.
- **Contract:**

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `GET /api/staff/clips?status=new\|approved\|rejected&festival=<id>&limit&before` | – | `200 {"clips": [StaffClip], "next", "open_count": 12}` (my clips only) | `400 bad_status`, `400 unknown_festival`, `400 invalid_request` (limit outside 1–50); `401`; `403` |
  | `PATCH /api/staff/clips/{id}` | `{"review_status": "approved" \| "rejected", "note": "…" (≤ 500)}` | `200 StaffClip` | `400 bad_review_status`, `400 bad_note` (not text), `400 note_too_long`, `400 invalid_request` (not JSON); `401`; `403`; `404` (not assigned to me, or the fan took the usage clause back) |
  | `GET /api/staff/workload` | – | `200 {"staff": [{"user_id","display_name","active","open","reviewed"}]}` (shows the shares are even) | `401`; `403` |

  - `StaffClip` = `ClipSummary` without owner details (no `original_name`), plus `"fan_label": "Fan #3f9a0c1e"` (8 hex digits of a hash of the owner's id), `"fan_tiktok": "@handle" | null`, `"review": {"status","note","by": {"display_name"},"at"} | null` and `"posts": [{"url","latest": {"views","shares"} | null,"source"}]` (`url` by video id, without the @handle; never TikTok's author name or title). The staff member's `GET /api/clips/{id}` answers the same StaffClip.
  - `User` gains `"active": bool` for staff accounts (BE-02's contract), false once deactivated.
  - A fan who takes the usage clause back (a newer terms version without it) leaves every staff answer: queue, `open_count`, workload, files (404) and PATCH (404); their `new` clips are released at the next share-out.
  - Staff may read the files, download, original and poster of clips assigned to them.
  - An approval calls `perks.hook(owner, "staff_pick")` (BE-09, never raises); `perks.read_facts` reads the fan's approved clips at the festival, first approved first. A later rejection does not take the perk back.

  CLI: `python -m glow.users deactivate --email …` and `activate --email …`; `add-staff` also shares out the waiting clips, and `list` shows `active` for staff.
- **Subtasks:**
  - [ ] Migration
  - [ ] Assignment at the end of a run (transaction, tie rule, terms check)
  - [ ] Reassignment on deactivation; assigning waiting clips on activation; CLI
  - [ ] Staff list with filters, pagination and `open_count`; review update
  - [ ] Workload endpoint
  - [ ] Staff access to the files of their clips
  - [ ] Tests: 3 staff and 30 finished clips give 10 each; deactivation re-shares; concurrent finishes stay even; fans get 403
- **Done when:** with 3 seeded staff accounts, 30 synthetic edits end up 10/10/10 (checked in the database); deactivating one shares their open clips between the other two.

### BE-16 · Follow TikTok posts made without GLOW, and the "with vs without GLOW" comparison

- **Parent:** US-13 · **Assignee:** Razvan Pica · **Estimate:** 3 · **Depends on:** BE-06, BE-07
- **Description:** generalise BE-06 and BE-07 so a followed post no longer needs a GLOW clip. The link checks, the stats
  providers and the refresh job stay the same. Staff get a "with GLOW vs without GLOW" comparison; these posts are for
  analysis only and never count for perks (team decision Q15).
- **Start from:** `glow/posts.py`, `glow/stats.py`, `glow/perks.py`, `glow/api.py`, `glow/migrations/011_external_posts.sql`, `tests/test_posts.py`, `tests/test_stats.py`
- **Migration `011_external_posts.sql`:**
  - `clip_posts.clip_id` becomes nullable (SQLite: rebuild the table, keeping existing rows as `origin = 'glow'`).
  - New columns: `origin` (`'glow'` / `'external'`) and `festival` (required for external posts; copied from the clip for GLOW posts).
  - `UNIQUE(platform, video_id)` stays, so a video is followed once, whatever its origin.
- **Contract:**

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `POST /api/posts` | `{"url": "<pasted text with a TikTok link>", "festival": "beachplease"}` | `201 Post` with `"origin": "external"`, `"clip_id": null`, `"festival"` | `400 not_a_tiktok_video`; `400 unknown_festival`; `409 already_tracked`; `409 external_post_limit` (50); `422 tiktok_video_unavailable`; `504 tiktok_unreachable` |
  | `GET /api/posts?origin=glow\|external\|all&limit&before` | – | `200 {"posts": [Post + {"latest": {"fetched_at","views","likes","comments","shares"} \| null, "source"}], "next"}` | `401` |
  | `DELETE /api/posts/{post_id}` | – | `204` (external posts only) | `404`; `409 use_clip_unlink` (GLOW posts are unlinked through BE-06) |
  | `GET /api/posts/{post_id}/stats`, `POST /api/posts/{post_id}/refresh` | – | same bodies as BE-07 | same errors as BE-07 |
  | `GET /api/staff/insights/origin?festival=<id>&source=real\|simulated` | – | `200 {"source","simulated","festival","min_n": 5,"groups": [{"origin": "glow","n","median_views","median_shares","low_sample"}, {"origin": "external", …}],"vs_external": 1.8 \| null}` | `401`; `403 forbidden` |

  - Every `Post` (BE-06's too) now carries `origin` and `festival`.
  - BE-07's clip-scoped stats endpoints stay, as aliases of the per-post ones.
  - `real` = posts whose latest snapshot comes from TikTok and that are verified; `simulated` = posts with simulated stats, labelled.
  - Perks evaluation (BE-09) ignores external posts (A14).
- **Subtasks:**
  - [ ] Migration (table rebuild; existing rows become `origin = 'glow'`)
  - [ ] `POST /api/posts`: reuse BE-06's URL checks and oEmbed; festival validation; limit of 50
  - [ ] List and delete endpoints for followed posts
  - [ ] Per-post stats and refresh endpoints; BE-07's clip-scoped ones become aliases
  - [ ] Check that the refresh job and both providers cover external posts unchanged
  - [ ] Staff comparison endpoint (medians, `low_sample`, `vs_external`)
  - [ ] Perks ignore external posts
  - [ ] Tests: a video is followed once across both origins, the limit, aliases unchanged, comparison maths
- **Done when:** a public TikTok made without GLOW is followed from `curl`, gets snapshots from the job, and appears in the staff comparison (never in perk progress); linking the same video to a GLOW clip afterwards gives 409.

### BE-17 · Events and reference recordings: staff upload, ingest, event catalogue

- **Parent:** US-14 · **Assignee:** Antonio Grosu · **Estimate:** 5 · **Depends on:** BE-01, BE-02 (staff role)
- **Description:** events move into the database. Staff create them and upload one long reference recording per event.
  GLOW checks and processes it once. Fans can upload only for events whose reference is ready (BE-03).
- **Start from:** `glow/events.py` (new), `glow/api.py`, `glow/agents/sync.py` (`reference_fingerprint`, `run(metadata_path)`), `glow/media.py`, `footage/metadata.json` (development seed), `glow/migrations/012_events.sql`, `tests/test_events.py` (new)
- **Migration `012_events.sql`:**
  - `events(id, festival, stage, night, starts_at, ends_at, created_by, created_at)`
  - `event_sets(event_id, artist, song, ref_start_s, ref_end_s)`
  - `references(id, event_id, path, sha256, kind ('video' | 'audio'), duration_s, recording_started_at, status ('uploading' | 'processing' | 'ready' | 'failed'), error, processing_s, uploaded_by, created_at, replaced_by)`
- **Contract** (staff only; fans get 403):

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `POST /api/staff/events` | `{"festival","stage","night","starts_at","ends_at","sets": [{"artist","song","ref_start_s","ref_end_s"}]}` (`sets` optional) | `201 Event` | `400 bad_event`; `400 unknown_festival`; `409 event_overlap` |
  | `GET /api/staff/events?festival=<id>` | – | `200 {"events": [Event]}` | `403` |
  | `PATCH /api/staff/events/{id}` | same fields | `200 Event` | `404`; `409 event_overlap` |
  | `POST /api/staff/events/{id}/reference?name=<file>&recording_started_at=<ISO>` | the file's bytes (≤ 10 GB, streamed to disk) | `202 {"reference": Reference}` | `400 bad_type`; `400 needs_audio`; `413 too_large`; `404` |
  | `GET /api/staff/events/{id}/reference` | – | `200 Reference` | `404` |

  - `Event = {"id","festival","stage","night","starts_at","ends_at","sets": [...],"reference": Reference | null}`
  - `Reference = {"id","kind","duration_s","recording_started_at","status","error","processing_s","covers": {"from","to"}}`
  - **Additions made while building it (additive only, PR #37):**
    - `Event` also has `"simulated": bool` (`true` for the development seed), and so has the `event` of the upload answer (`POST /api/runs`).
    - More errors:
      - `400 bad_recording_started_at` (not ISO 8601 with a time zone, or outside 2020 to 5 years from now; event times outside that range are `400 bad_event`);
      - `400 empty_upload` (a reference of 0 bytes);
      - `400 invalid_request` (an event body that is not `Content-Type: application/json`);
      - `413 too_large` (an event body over 1 MB, which still fits a set list of 500 songs).
    - `festival` is optional on `GET /api/staff/events`: without it, every event is listed, in `starts_at` order.
    - `PATCH` takes only the fields that change; `sets` is replaced only when it is sent.
    - Ids look like `ev_3f9a1c2b` and `ref_8f3k2a9c`; the development seed's event keeps its own id.
    - The table is `event_references`, not `references` (an SQL keyword). `event_sets` has a `position` column and both `events` and `event_sets` have an `extra` JSON column for what only the development seed has.
    - `recording_started_at` left out at upload: the reference starts when the event does, and moves with a `PATCH` of the event.
    - The event's `reference` is its newest upload. Fans keep using the newest `ready` one until a replacement is `ready` itself.
- **Ingest job:** runs on the shared worker, ahead of fan jobs for the same event:
  1. probe the file and check it has sound;
  2. extract the 48 kHz audio;
  3. fingerprint the whole recording (`reference_fingerprint`, already cached by file);
  4. warm the analysis cache (BE-18) once that exists;
  5. set the status to `ready`.
- **`events.metadata_for(event) -> Path`:** writes the event's metadata in the shape of `footage/metadata.json`: the sets, `reference_audio`, and `cameras` (the reference as role `close` when it has video, `master_offset_s` 0). SYNC, SENT, POW and HOOK keep working unchanged.
- **Development seed:** on an empty database in development, the synthetic event from `footage/metadata.json` is imported with its reference, so the tests and the demo keep working.
- **Replacing a reference:** a new upload replaces it. Clips already edited keep their files, and the cache keys include the file hash (BE-18).
- **Subtasks:**
  - [ ] Migration
  - [ ] Event create/list/update with the overlap check
  - [ ] Streamed reference upload (≤ 10 GB) with type and sound checks
  - [ ] Ingest job and statuses
  - [ ] `metadata_for(event)`; the agents run unchanged on it
  - [ ] Development seed from `footage/metadata.json`
  - [ ] Tests: event overlap, upload checks, ingest of the synthetic `stage_cam.mp4`, `metadata_for` equals today's metadata for the seed event
- **Done when:**
  - A staff account creates an event, uploads the synthetic `stage_cam.mp4` as its reference, and it becomes `ready`.
  - A fan upload of `fan_01` for that event gives the same edit as today, and every `glow.verify` check passes.
  - A 1-hour reference is processed, with its processing time recorded in the PR.

### BE-18 · Reference analysis cache: each part analysed once

- **Parent:** US-15 · **Assignee:** Antonio Grosu · **Estimate:** 3 · **Depends on:** BE-17 (can be built on the synthetic reference first)
- **Description:** a cache for analyses of a reference, per kind of analysis and per fixed chunk, so overlapping fan clips
  reuse what was already computed. It generalises the whole-reference fingerprint cache SYNC already has.
- **Start from:** `glow/refcache.py` (new), `glow/agents/sync.py:92` (`reference_fingerprint`, today's cache), `glow/music.py` (`music_map`, `beats`, `drops`), `glow/agents/pow.py:437`, `glow/agents/sent.py:264` (decoding the reference window), `glow/doctor.py`, `tests/test_refcache.py` (new)
- **Design:**
  - **Key:** reference sha256 + kind + chunk index + kind version.
  - **Kinds:** `fingerprint` (whole file; today's cache moves here), `audio48k` (decoded sound per chunk), `music` (beats and drops per chunk). A new kind is one more entry, without touching the others.
  - **Chunks:** 30 s each. A kind that needs context computes each chunk with a 5 s margin and keeps only its own 30 s.
  - **Storage:** files under `runs/cache/ref/<sha>/<kind>/<chunk>.npz`, written under a temporary name and renamed (atomic). A lock per key means two clips that need the same missing chunk compute it once.
  - **API:** `refcache.get(ref, kind, start_s, end_s)` returns the stitched result for any window. POW's music map and SENT's reference decode go through it.
  - **Report:** `cache: {hits, misses, seconds_saved}` in `glow.json`.
  - **Fallback:** if beats stitched from chunks turn out worse than today's per-window beats on the synthetic footage, cache the per-chunk onset envelope (the expensive part) and keep the grid fit per window.
- **Subtasks:**
  - [ ] `refcache` module: keys, atomic writes, locks, versions
  - [ ] Move SYNC's fingerprint cache into it, with the same behaviour
  - [ ] `audio48k` chunks; SENT reads the reference window through the cache
  - [ ] `music` chunks and stitching; POW's music map through the cache; check beats and drops are unchanged on the synthetic footage
  - [ ] Cache stats in `glow.json`, and the cache size in the doctor check
  - [ ] Tests: hit and miss, a partial overlap computes only the missing chunks, a version bump invalidates, a replaced file never hits, the same chunk needed twice at once is computed once, a corrupt entry is recomputed
- **Done when:** running `fan_01`…`fan_06` twice shows misses the first time and only hits the second; beats, drops and every `glow.verify` check are unchanged; the PR reports the reference-side seconds per clip before and after.

### BE-19 · Perk code redemption by staff

- **Parent:** US-16 · **Assignee:** Razvan Pica · **Estimate:** 2 · **Depends on:** BE-09
- **Description:** staff check a fan's festival-perk code and mark it used, once.
- **Start from:** `glow/perks.py`, `glow/api.py`, `glow/migrations/013_perk_redemptions.sql`, `tests/test_perks.py`
- **Migration `013_perk_redemptions.sql`:** `user_perks` gains `used_at` and `used_by`.
- **Contract** (staff only):

  | Method · path | Success | Errors |
  | --- | --- | --- |
  | `GET /api/staff/perks/{code}` | `200 {"code","perk": {"perk_id","title","festival"},"status": "valid" \| "used" \| "demo","used_at","used_by": {"display_name"} \| null}` | `404 invalid_code`; `429 too_many_checks`; `403` |
  | `POST /api/staff/perks/{code}/redeem` | `200` (same body, status `used`) | `409 already_used`; `409 demo_code`; `404`; `429`; `403` |

  Codes are case-insensitive. Each staff member may check at most 30 codes a minute. Redemption runs inside `BEGIN IMMEDIATE`.
- **Subtasks:**
  - [ ] Migration
  - [ ] Check endpoint
  - [ ] Redeem endpoint, safe against two redeems at once
  - [ ] Rate limit
  - [ ] Tests: two redeems racing, demo code, unknown code, rate limit, fans get 403
- **Done when:** two parallel redeems of the same code give exactly one 200 and one 409 (test); the fan's wallet shows "folosit".

### BE-20 · Terms acceptance

- **Parent:** US-17 · **Assignee:** Razvan Pica · **Estimate:** 1 · **Depends on:** BE-02
- **Description:** versioned terms that every fan accepts at sign-up (BE-02 passes the version), and again when they change. The usage clause (the festival may use any GLOW
  video, team decision Q10) is what lets BE-15 assign clips to staff.
- **Start from:** `glow/terms.py` (new), `data/terms/` (new, one Markdown file per version), `glow/api.py`, `glow/migrations/014_terms.sql`, `tests/test_terms.py` (new)
- **Migration `014_terms.sql`:** `terms_acceptances(user_id, version, accepted_at, PRIMARY KEY(user_id, version))`
- **Contract:**

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `GET /api/terms` (public) | – | `200 {"version": "2026-12-12","title","summary","text_md","draft": true}` | – |
  | `POST /api/terms/accept` | `{"version"}` | `204` | `409 not_current_version`; `401` |
  | `GET /api/me` | – | adds `"terms": {"current_version","accepted_version" \| null}` | – |
  | `POST /api/runs`, `POST /api/groups/{id}/clips` | – | unchanged | `403 terms_not_accepted` until the current version is accepted |

  `terms.has_usage_clause(user_id)` is what BE-15 checks.
- **Texts:** `data/terms/<version>.md`, with `usage_clause: true` in its front matter. The first version is a placeholder marked draft until the festival's legal text arrives (Q19).
- **Subtasks:**
  - [ ] Migration
  - [ ] Loader for the versioned texts
  - [ ] Endpoints
  - [ ] Upload guard
  - [ ] `has_usage_clause`
  - [ ] Tests
- **Done when:** a new user cannot upload until they accept (403, then accept, then 201); publishing a new version asks again.

### BE-21 · Password reset by email

- **Parent:** US-18 · **Assignee:** Razvan Pica · **Estimate:** 2 · **Depends on:** BE-02
- **Description:** a single-use, 30-minute reset link sent by email through a provider interface.
- **Start from:** `glow/auth.py`, `glow/mail.py` (new), `glow/migrations/015_password_resets.sql`, `glow/api.py`, `tests/test_auth.py`
- **Migration `015_password_resets.sql`:** `password_resets(token_hash PK, user_id FK, created_at, expires_at, used_at)`
- **Contract:**

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `POST /api/auth/password-reset` | `{"email"}` | `202 {"sent": true}`, always the same | `400 invalid_email` |
  | `POST /api/auth/password-reset/confirm` | `{"token","password"}` | `200 {"user": User}` and the session cookie; every other session of that user is revoked | `400 weak_password`; `410 reset_link_expired` (expired or already used) |

  The link in the email is `https://<domain>/#/reset/<token>`.
- **`glow/mail.py`:** a `MailProvider` interface. The server uses an SMTP or HTTP email provider (choice: Q16; credentials in the server's git-ignored env file). Development and tests use a console provider that prints the link.
- **Subtasks:**
  - [ ] Migration
  - [ ] Mail provider interface and the console provider
  - [ ] Request endpoint: always the same answer, at most 3 links per email per hour, older links voided
  - [ ] Confirm endpoint: single use, 30 minutes, other sessions revoked
  - [ ] Romanian email text
  - [ ] Tests
- **Done when:** with the console provider, the whole reset works from `curl`; with the real provider, the email arrives in a team inbox; an expired or used link gives 410.

### BE-22 · CHOIR agent: one montage from many phones at the same part of the concert

- **Parent:** US-20 · **Assignee:** Antonio Grosu · **Estimate:** 5 · **Depends on:** none (command line first, like BE-12)
- **Description:** implement `glow/agents/choir.py`, today a stub. It is a beat montage of many phones over one phone's
  continuous sound, with explainable rules like POW and CREW, then HOOK, the validator, the renderer and verify.
- **Start from:** `glow/agents/choir.py` (stub), `glow/agents/sync.py` (`locate`, sections), `glow/agents/sent.py`, `glow/music.py`, `glow/look.py`, `glow/agents/pow.py` (beat grid, window helpers), `glow/agents/hook.py`, `glow/orchestrator.py`, `glow/edl.py` (`apply_mix_plan`), `style/beachplease_style.md` §4, `tests/test_choir.py` (new), `footage/fans/fan_01…06.mp4`, `footage/metadata.json` (the chorus of "Talk": master 14.0–19.6 s)
- **Contract (Python):**
  - `choir.run(clips, syncs, sents, part, run_dir, metadata_path) -> dict`, where `part` is `{"section": "chorus"}` or `{"from_s", "to_s"}` on the master timeline.
  - It writes `runs/<run_id>/choir.json` (+ `choir.png`): `{"agent": "CHOIR", "part": {...}, "clips": [{"clip","master_offset_s","covers_part","usable_s","singing_s","used","shots","seconds_on_screen","why_not"}], "soundtrack": "fan:<clip>", "shots": [{"source","master_in_s","master_out_s","beat","reason"}], "phones_used": 6, "seconds", "_edl": {EDL v1}}`.
  - `orchestrator.run_choir(clips, part, run_dir, on_step, metadata_path)` runs SYNC and SENT on each clip, then CHOIR, HOOK, validate, render and verify, with the same report and `on_step` events as `run()`. Append it like `run_crew`, without touching `run()`.
  - CLI: `python -m glow.agents.choir footage/fans/*.mp4 --section chorus [--run runs/x] [--no-render]`.
- **Rules (v1):**
  - only clips with SYNC `ok` that cover the part;
  - the soundtrack is the covering clip with the least nearby talking (SENT);
  - one shot per beat (a fast montage), never the same phone twice in a row;
  - at each beat, prefer a phone whose fan is singing (SENT), then the phone shown least so far;
  - never a frame LOOK marks unusable;
  - EDL v1 with every source `kind: fan`, `audio.source` = the soundtrack, SENT's mix plan for that phone, and a reason on every segment;
  - no official cameras.
- **Shared code with CREW:** if BE-12 (#22) is merged first, reuse its helpers instead of copying them. Do not build on unmerged code.
- **Subtasks:**
  - [ ] Pick the part (a section from SYNC's `locate`, or times) and the phones that cover it
  - [ ] Soundtrack choice (covers the part, least nearby talking)
  - [ ] Beat montage: one beat per shot, singing first, then fairness; LOOK never shows unusable frames
  - [ ] EDL, `choir.json` and the debug plot `choir.png`
  - [ ] HOOK on the CHOIR edit (the same input HOOK takes from POW and CREW)
  - [ ] `orchestrator.run_choir` and the CLI
  - [ ] Tests on the 6 synthetic phones (`needs_footage`) and on the hard cases: one phone not synced, one blocked view, fewer than 2 phones
  - [ ] Render the chorus of "Talk" from all 6 phones; watch and listen to it (CLAUDE.md §11)
- **Done when:**
  - On `fan_01`…`fan_06` with `--section chorus`, the EDL validates and every `glow.verify` check passes.
  - Cuts fall on the beat grid within 1 frame; all usable phones appear; `fan_01`'s blocked view (14.40–14.93 s) is never shown.
  - The soundtrack is one continuous recording.
  - The render was watched and listened to.
  - The placeholder CHOIR clip in the web app can be replaced by this render, labelled with what it really is.

### BE-23 · GLOW's LLM planning step: EDL by tool call, validated, with a fallback to the rules

- **Parent:** US-21 · **Assignee:** Antonio Grosu · **Estimate:** 5 · **Depends on:** none (the agents, `glow/edl.py` and `glow/orchestrator.py` are merged)
- **Description:** a planner between HOOK and the render, for every flow (`run`, `run_crew`, `run_choir`). It asks Claude
  for an EDL through a tool call, checks it with `glow.edl.validate()`, returns the problems for at most 2 more tries,
  and falls back to the rule-based EDL on any failure.
- **Start from:** `glow/planner.py` (new), `glow/orchestrator.py` (`run`, `run_crew`, `run_choir`: the line `edl = hook["_edl"]`), `glow/edl.py` (`validate`, `compute_metrics`; `python -m glow.edl schema` gives the JSON Schema), `glow/agents/hook.py` (caption rules), `style/beachplease_style.md`, `CLAUDE.md` §4–§6, `requirements.txt` (`anthropic==2.18.0`, already pinned), `tests/test_planner.py` (new)
- **Contract (Python):**
  - `planner.plan(rule_edl, facts, run_dir, timeout_s=20) -> {"edl", "used": "llm" | "rules", "tries", "problems", "reasons": [...], "tokens": {...}, "seconds", "why_rules": str | None}`. It writes `runs/<run_id>/planner.json` (the facts sent, every reply, the validator's problems) so the step can be debugged.
  - `planner.facts(sync, sent, pow_or_crew_or_choir, hook, metadata) -> dict`: a compact summary of the agents' results, not the raw bins.
  - In each `run*`, `edl = planner.plan(hook["_edl"], …)["edl"]`, reported as a step `{"step": "plan", "line": "GLOW: …"}`. Nothing else in the orchestrator changes, which keeps merges with other branches simple.
- **Claude API** (from the `claude-api` reference, checked 2026-12-12):
  - **Model and thinking:** `claude-opus-5-5` with adaptive thinking. Set `output_config.effort` explicitly (start at `medium`, the model's default, and measure `high`). Non-streaming, `max_tokens` around 16000.
  - **No forced tool calls:** forced `tool_choice` (`any` / `tool`) returns a 400 on this model. Use one strict tool, `submit_edl`, with `strict: true`, `additionalProperties: false` and `required` fields, `tool_choice` `auto`, and a system prompt that tells the model to answer only by calling `submit_edl`.
  - **Validation:** validate the tool input yourself with `glow.edl.parse()` and `validate()`. If the EDL schema cannot be made strict-compatible, keep the tool non-strict and rely on the same local validation.
  - **Retry loop:** send the validator's problems back as a `tool_result` with `is_error: true`, then ask again. 3 tries in total.
  - **Refusals:** check `stop_reason` before reading content (`refusal`, `max_tokens`). Turn on the server-side refusal fallback: the beta endpoint, `betas=["server-side-fallback-2026-07-01"]`, `fallbacks="default"`.
  - **Prompt caching:** the fixed rules, the style guide and the tool schema go first, with `cache_control`; the clip's facts go after. Check `usage.cache_read_input_tokens` on the second clip.
  - **Timeouts and errors:** `client.with_options(timeout=…, max_retries=1)`. `anthropic.APIConnectionError`, `APITimeoutError`, `RateLimitError` and `APIStatusError` all fall back to the rules. A missing key falls back without calling.
  - **Credentials:** `ANTHROPIC_API_KEY` in the server's git-ignored env file; locally, `ant auth login` or the key.
- **Subtasks:**
  - [ ] `planner.facts()`: a compact, deterministic summary of the agents' results (sorted keys, rounded numbers, so the cache and tests stay stable)
  - [ ] System prompt from CLAUDE.md §4 and §6 and the style guide; the `submit_edl` tool from the EDL schema, plus a `reasons` field in Romanian
  - [ ] Call, local validation, and up to 2 retries with the validator's problems as `is_error` tool results
  - [ ] Fallback to the rules on a refusal, timeout, API error, missing key or 3 failed tries; `why_rules` says which
  - [ ] Caption check: artist and song only when SYNC is `ok`, plus HOOK's length, line and character limits
  - [ ] Hook `planner.plan` into `run`, `run_crew` and `run_choir`, with the `plan` step; record it in `glow.json` and `planner.json`
  - [ ] Tests with a fake Claude client (no network): a valid EDL, an invalid one fixed on retry, still invalid after 3 tries, timeout, refusal, no key
  - [ ] On the real API with the 6 synthetic phones: every render passes `glow.verify`, watched and listened to; tokens, cost and seconds per clip in the PR
- **Done when:**
  - All 6 synthetic phones are planned by the LLM, pass the validator and every `glow.verify` check, and were watched and listened to (CLAUDE.md §11).
  - Run without a key, the same command renders the rules' plan, reports `used: "rules"`, and takes the same time as today.
  - The PR reports tokens, cost and the planner's seconds per clip, and shows two clips' captions and reasons side by side with the rules' version.

### BE-24 · CHOIR runs through the API, for staff

- **Parent:** US-22 · **Assignee:** Razvan Pica · **Estimate:** 3 · **Depends on:** BE-22 (CHOIR agent), BE-17 (events), BE-04 (clips); all merged
- **Description:** staff start a CHOIR run for an event and a part of the concert. It works like crew runs (BE-13,
  `glow/crew_runs.py`): a `clips` row, the editing worker's queue, the stored events and their stream, the run's files.
- **Start from:** `glow/crew_runs.py` (the pattern to copy), `glow/orchestrator.py` (`run_choir`), `glow/clips.py`, `glow/events.py`, `glow/festivals.py`, `glow/terms.py` (`has_usage_clause`), `glow/staff_api.py`, `glow/migrations/016_choir_runs.sql` (new), `tests/test_choir_runs.py` (new)
- **Migration `016_choir_runs.sql`:** `clips.kind` also allows `'choir'` (SQLite: rebuild the table, keeping every row and index); `clips` gains `event_id` for CHOIR runs if it is not there yet.
- **Contract** (staff only):

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `GET /api/staff/events/{id}/choir/coverage?section=chorus` (or `from_s` and `to_s`) | – | `200 {"part", "phones": 6, "usable": 5, "why_not": null, "why_not_code": null}` | `404`; `400 invalid_request`; `403` |
  | `POST /api/staff/events/{id}/choir` | `{"part": {"section": "chorus"} \| {"from_s","to_s"}}` | `201 {"id": "<clip id>"}` | `404`; `400 invalid_request`; `409 not_enough_phones` (+ `why_not`, `why_not_code`); `409 choir_run_in_progress` (+ `id`); `403` |
  | `GET /api/staff/events/{id}/choir` | – | `200 {"runs": [ClipSummary + {"part","credits": [{"fan_label","tiktok","seconds_on_screen"}],"left_out","error_code"}]}` | `404`; `403` |
  | `GET /api/runs/{id}/events`, `/files/{name}`, `POST /api/runs/{id}/retry`, `GET /api/clips/{id}[/download\|/original\|/poster.jpg]` | – | allowed for every staff member on CHOIR runs; `404` to fans | – |

  Only fan clips whose owner accepted a terms version with the usage clause are used (Q21).

  *Added while building (2026-12-13):* `part` in answers is `{"section","song","artist","from_s","to_s"}` (where the
  part is on the master timeline; `section`, `song` and `artist` are `null` for a range). A `section` may come with an
  optional `song` (query `&song=`, or in the body) when several songs have it; without it, CHOIR's own rule picks one.
  `why_not_code`, as BE-11/BE-13's: `no_phones` ("No phone filmed the chorus of Talk"), `one_phone` ("Only one phone
  filmed the chorus of Talk"), `too_few_usable` ("Only one of the 3 phones that filmed … can be used: <reasons>"); the
  app maps the code to Romanian. `400 invalid_request`: a section the event's set list does not know (the detail lists
  the ones it knows), a range that does not end after it starts, a missing part. In the list: `left_out` (plain lines:
  clips still being edited, phones whose fan has not accepted the usage clause, …, counted, never named) and
  `error_code` (`choir_not_possible` when CHOIR refused the phones, e.g. no beat heard in the part). `credits` is `[]`
  until the run is finished. A failed run can be tried again by any staff member (`409 choir_run_in_progress` while
  another run of the event is in progress).

  *Privacy (review of PR #77, coordinator's decision following BE-15 and CLAUDE.md §4; the team can loosen it later):*
  - `fan_label` in `credits` is the run's own: "Fan 1", "Fan 2", … in order of seconds on screen. It is never BE-15's
    `Fan #<hash>`, so staff cannot tie a credit to that fan's clips in their review queue.
  - `tiktok` is the `@handle` of a post the fan linked only when the account is verified as theirs (BE-08), as for
    BE-15's `fan_tiktok`. A checked post only proves the video exists, so `tiktok` is `null` until BE-08's real connect
    exists; the field stays in the contract.
  - A fan who takes the usage clause back after the run: their raw video is no longer served
    (`GET /api/clips/{id}/original` answers `404` and `before_url` is `null` when theirs is the run's "before"), and
    they are dropped from `credits`. The rendered CHOIR clip stays as it is: whether a finished clip must be re-made or
    withdrawn is the team's open question (Q21).
- **Subtasks:**
  - [ ] Migration 016 (table rebuild, every row kept)
  - [ ] Coverage: the event's stored fan clips that cover the part, with SYNC `ok`, owners with the usage clause
  - [ ] Start: refusals in order, videos hard-linked into a staging folder, saved inside `BEGIN IMMEDIATE` (as crew runs)
  - [ ] The worker runs `orchestrator.run_choir` for `kind = 'choir'`; events, files and download for staff
  - [ ] The event's CHOIR list with credits from `choir.json`
  - [ ] Tests: coverage, not enough phones, run in progress, a fan gets 403, restart queues it again
- **Done when:** a staff account starts a CHOIR run of the synthetic chorus from `curl`, follows its events, downloads the clip (watched and listened to), and the credits list the phones used.

### BE-25 · EDL "official highlight" mode: validator, renderer and verify for clips made only from official cameras

- **Parent:** US-23 · **Assignee:** Antonio Grosu · **Estimate:** 3 · **Depends on:** none
- **Description:** today every EDL is a fan edit: at least 60% fan footage, and the fan's own sound. DIRECTOR's highlights
  are made only from official cameras, so the EDL gets a `purpose` with its own rules. Fan edits keep exactly today's rules.
- **Start from:** `glow/edl.py` (model, `validate`, `compute_metrics`), `glow/render.py`, `glow/verify.py`, `tests/test_edl.py`, `tests/test_render.py`
- **Contract:**
  - `EDL.purpose`: `"fan_edit"` (default, today's rules unchanged) or `"official_highlight"`.
  - In `official_highlight`: every source is `official`; `audio.source` is the official camera whose sound plays; that camera covers every moment used; no fan sources; no near-sound gains. The 60% rule does not apply.
  - `python -m glow.edl schema` shows the field. Old EDLs without it stay valid as fan edits.
- **Subtasks:**
  - [ ] `purpose` in the model, default `fan_edit`
  - [ ] Validator rules per purpose (fan rules unchanged; official rules above)
  - [ ] Renderer: the soundtrack from the official camera in `official_highlight`
  - [ ] Verify: the same frame and sound checks, against the official soundtrack
  - [ ] Tests: every existing EDL test still passes; a valid official highlight; a fan source refused in it; an official-only fan edit still refused
- **Done when:** a hand-written official highlight of the synthetic drop renders and passes every `glow.verify` check (watched and listened to), and all existing tests pass unchanged.

### BE-26 · DIRECTOR agent: moment library and highlight clips from the official cameras

- **Parent:** US-23 · **Assignee:** Antonio Grosu · **Estimate:** 5 · **Depends on:** BE-25
- **Description:** implement `glow/agents/director.py`, today a stub. It scores moments in the official cameras with
  explainable rules, writes a moment library, and renders the top moments as vertical highlights in the new mode.
- **Start from:** `glow/agents/director.py` (stub), `glow/music.py` (beats, drops), `glow/refcache.py` (reference cache), `glow/look.py`, `glow/agents/pow.py` (beat-grid and letterbox helpers), `style/beachplease_style.md` §4, `footage/metadata.json` (cameras and roles; drops at 10.0 s and 20.4 s, pyro at 10.0–11.6 s and 20.4–22.0 s), `footage/ground_truth.json`, `tests/test_director.py` (new)
- **Contract (Python):**
  - `director.run(metadata_path, run_dir, top_n=3, render=True) -> dict`
  - It writes `runs/<run_id>/director.json`: `{"agent": "DIRECTOR", "moments": [{"master_s","end_s","kind": "drop" | "pyro" | "crowd_peak" | "chorus","camera","score","reasons"}], "highlights": [{"moment","edl","video","seconds"}]}`, plus `director.png`.
  - CLI: `python -m glow.agents.director [--metadata footage/metadata.json] [--top 3] [--run runs/x] [--no-render]`.
- **Rules (v1):**
  - drops from the music map;
  - pyro from sudden brightness in a camera;
  - crowd peaks from the sound's energy;
  - the chorus from the set list;
  - moments that overlap are merged.
  - Each highlight runs 10–20 s on the beat: a bar of build-up, then the moment; the stage camera by default, and the drone or behind-the-artist camera letterboxed at a drop; the sound is the reference camera's own.
- **Subtasks:**
  - [ ] Moment detection (drops, pyro, crowd peaks, chorus), with a score and reasons
  - [ ] Moment library `director.json` and the debug plot
  - [ ] Highlight EDLs in `official_highlight` mode, on the beat, with the style guide's letterbox at drops
  - [ ] Render and verify each highlight; CLI
  - [ ] Tests on the synthetic cameras: both drops and both pyro moments found within 0.2 s of `metadata.json`, none invented; a silent recording gives no moments
- **Done when:** on the synthetic official cameras, the moment library matches the known drops and pyro, the 3 highlights pass every `glow.verify` check, and they were watched and listened to.

### BE-27 · ECHO learns: proposals of edit settings, staff apply them, POW and HOOK use them

- **Parent:** US-24 · **Assignee:** Razvan Pica · **Estimate:** 5 · **Depends on:** BE-14 (insights, merged)
- **Description:** ECHO turns the insights into a proposal of edit settings with evidence. A staff member applies it,
  and POW and HOOK read the active settings, inside the rules. Today's rules are version 0.
- **Start from:** `glow/agents/echo.py`, `glow/echo_api.py`, `glow/style_params.py` (new: the active settings, with today's values as defaults), `glow/agents/pow.py` and `glow/agents/hook.py` (read the settings; coordinate with Antonio, who owns them), `glow/migrations/017_echo_params.sql` (new), `tests/test_echo_learning.py` (new)
- **Migration `017_echo_params.sql`:** `echo_params(version PK, params JSON, evidence JSON, simulated, source, festival, proposed_at, applied_by, applied_at, reverted_at)`;
  `source` / `festival` are the slice a proposal learned from (festival NULL = every festival; both NULL for version 0); version 0 is a row whose params `{}` mean every setting at today's value (`glow/style_params.py` is the only place those
  values are written). Added while building: `echo_params_log(seq, version, action apply|revert, user_id, at)`, every apply
  and revert, never changed: the audit and the history. The active version is that log replayed as a stack (apply pushes,
  unless the version is already active; revert pops; empty = version 0), so two staff applying the same version at once
  both show, and revert always returns to the version active before. `applied_by` / `applied_at` / `reverted_at` hold the
  latest of each.
- **Settings v1** (version 0 = today's rules, so the defaults give exactly today's EDLs):

  | Setting | Bounds | Read by | Version 0 | What it does |
  | --- | --- | --- | --- | --- |
  | `hook_order` | the kinds of moment HOOK knows | HOOK | `null`: the strongest moment that fits | the first listed kind with a moment that can open the clip opens it (the strongest of that kind); unlisted kinds after, by strength |
  | `shot_beats` | 2–4 | POW | 2 | length of the scale shot (drone / crowd cam) at a drop, in beats. **Never proposed by ECHO** (see below) |
  | `target_duration_s` | 10–60 | POW | `null`: the fan's moments decide | each second POW's window is away from it costs 1.0 (more than any second of content brings), so the window aims at it; it grows only through music or emotion, never through talking today's window leaves out (SENT's talking events); peaks are still never cut, HOOK adds 1–2 s |
  | `official_share_at_drop` | 0–40%, never pushing the fan under 60% | POW | 0.40 (only the 60% rule limits it) | scale shots are left out, weakest drop first, until official cameras are at most this share; the ending on the fan is then decided again without them; the stage cam over an unusable picture always stays; never adds official footage |

  From ECHO's buckets: clip length `≤15 s` → 12 s, `15–30 s` → 22, `30–60 s` → 45, `> 60 s` → 60; official `0%` → 0,
  `1–20%` → 0.20, `21–40%` → 0.40. Shot length: no value. The evidence is the whole clip's average shot, which a longer
  or shorter drone shot does not move (measured: `shot_beats` 3 made every synthetic phone's average shot longer), so
  `shot_beats` stays at today's 2 in every proposal and its sentence says why. **Follow-up:** a setting that changes the
  average shot (the number of cuts) needs its own card.

- **Contract** (staff only):

  | Method · path | Request | Success | Errors |
  | --- | --- | --- | --- |
  | `POST /api/staff/echo/proposals` | `{"source": "real" \| "simulated", "festival"}` | `201 {"version","params","evidence": [{"setting","value","groups","n","vs_overall","sentence"}],"simulated","source","festival"}` | `409 not_enough_data`; `400 bad_source`; `400 unknown_festival`; `403` |
  | `POST /api/staff/echo/proposals/{version}/apply` | – | `200 {"active": version}` | `404 not_found`; `403` |
  | `POST /api/staff/echo/revert` | optional `{"version": N}` | `200 {"active": previous}` | `409 nothing_to_revert`; `409 version_not_active` (+ `"active"`); `403` |
  | `GET /api/staff/echo/params` | – | `200 {"active": {...}, "history": [...]}` | `403` |

  Every run's `glow.json` records the settings version it used and whether it was simulated:
  `"style_params": {"version", "simulated", "label": "SIMULAT" | null, "params"}` (solo, crew and CHOIR runs; CREW and CHOIR
  plan their own cuts, so only `hook_order` changes them).
  As built: `evidence[].groups` = the dimension's groups compared (`value, label, n, vs_overall, low_sample`); `n` and
  `vs_overall` are the driving group's, both `null` for a setting that keeps today's value (its sentence says so). A
  group drives a value only with n ≥ 5 (and, on one festival's slice of the simulated data, the insights headline's 20 in
  and 20 outside) and `vs_overall` > 1; none for any setting → `409`. `source=real` has no rows yet → `409`.
  Only `"festival": null` or no `festival` means every festival; anything else must be a festival id (`400`). Every
  sentence names the slice ("În datele simulate ale festivalului Galaxia, …" / "În datele simulate din toate
  festivalurile, …"), and the slice is stored with the version.
  `active` = `{"version","params","evidence","simulated","label","source","festival","proposed_at","applied_at","applied_by": {"id","display_name"} | null}`;
  `history` = every apply and revert, newest first: `{"version","action": "apply" | "revert","at","by": {"id","display_name"},"simulated","source","festival","params"}`.
  No email address anywhere. Applying version 0 is allowed (back to today's rules, revertible). A version number past
  SQLite's range is `404`. **Revert:** the frontend (FE-22) sends `{"version": <the active version it shows>}`, so two
  staff tapping "Revino" at once undo one version: the second gets `409 version_not_active` with the version that is
  active now. A revert without a body still works (undoes whatever is active).
- **Subtasks:**
  - [ ] `style_params.py`: the active settings with today's values as defaults; bounds enforced
  - [ ] Proposals from the insights: the best group per setting with n ≥ 5, a sentence per value, the simulated flag
  - [ ] Apply, revert, history (migration 017)
  - [ ] POW and HOOK read the settings; `glow.json` records the version
  - [ ] Tests: the defaults give exactly today's EDLs on the synthetic phones; extreme settings still validate; a group with n < 5 never drives a proposal; apply and revert
- **Done when:** a simulated proposal is applied from `curl`, the next edit of `fan_01` uses it (its `glow.json` says so) and passes every `glow.verify` check (watched); revert restores today's edit exactly.

### BE-28 · Backups of every demo step, with a manifest and the demo runbook

- **Parent:** US-25 · **Assignee:** Razvan Pica · **Estimate:** 3 · **Depends on:** none (agents, CREW and CHOIR are merged)
- **Description:** one script that renders and checks a backup of every demo step, writes a manifest, and the runbook
  that says what to show when.
- **Start from:** `scripts/make_backups.py` (new), `glow/orchestrator.py` (`run`, `run_crew`, `run_choir`), `glow/run.py` (`--backup`), `scripts/smoke_test.sh`, `docs/deploy.md`, `docs/demo-runbook.md` (new), `demo/`
- **Contract:**
  - `python scripts/make_backups.py [--footage synthetic|real]` writes into `demo/`:
    - `backup_render.mp4` (the solo `fan_01` edit), `backup_crew.mp4`, `backup_choir.mp4`;
    - each run's JSON (`sync`, `sent`, `pow`, `hook`, `edl`) for the studio's replay;
    - `backups.json`: file, footage, made at, `simulated`, the `glow.verify` result.
  - It refuses to write a backup that fails a check.
- **Subtasks:**
  - [ ] The script: the three runs, verify, copy into `demo/`, the manifest
  - [ ] JSON results packed for the studio's replay (the web app's placeholder format)
  - [ ] `docs/demo-runbook.md`: every demo step, what to click, the backup for each, where the copies live (demo laptop, server)
  - [ ] Watch and listen to the three backups
- **Done when:** on the synthetic footage the script writes the three backups and the manifest, every backup passes `glow.verify`, all three were watched and listened to, and a teammate followed the runbook once.

### BE-29 · Timings on real footage against the 2-minute target

- **Parent:** US-25 · **Assignee:** Razvan Pica · **Estimate:** 2 · **Depends on:** Steze's real footage
- **Description:** time the whole chain on the real footage, clip by clip and step by step, on the demo laptop and on the server.
- **Start from:** `scripts/timings.py` (new), `glow/orchestrator.py` (the `seconds` in each report), `scripts/refcache_bench.py` (for the cache's effect), `docs/timings.md` (new)
- **Subtasks:**
  - [ ] The script: run every real clip, collect each step's seconds, with an empty and a warm reference cache
  - [ ] `docs/timings.md`: a table per machine (laptop, server) against the 2-minute target, with the slowest step named
  - [ ] Note on the card while the footage is still with Steze
- **Done when:** `docs/timings.md` has real numbers from both machines, and any clip over 2 minutes is named with its slowest step.

### BE-30 · CI for the backend: tests in the Docker image on every PR and push to main

- **Parent:** US-26 · **Assignee:** Razvan Pica · **Estimate:** 2 · **Depends on:** none
- **Description:** a GitHub Actions workflow that builds the Docker image (cached) and runs `pytest` and the doctor
  check in it, on every pull request and every push to `main`. Then require it before merging.
- **Start from:** `.github/workflows/backend.yml` (new), `Dockerfile`, `docker-compose.yml`, `pytest.ini`, `tests/conftest.py` (`needs_footage`), `glow/doctor.py`, `README.md` (add the badge and how CI works)
- **Contract:**
  - Triggers: `pull_request`, and `push` to `main`.
  - Job `backend`: build the image with the GitHub Actions cache, then `docker compose run --rm glow pytest -q` and `docker compose run --rm glow python -m glow.doctor`.
  - The doctor's `footage` warning is allowed in CI (there is no footage); any other failure fails the job.
  - The job summary shows the counts of passed, skipped and failed tests.
- **Subtasks:**
  - [ ] Workflow with the cached image build
  - [ ] `pytest` and `glow.doctor` in the container; the footage warning allowed, everything else fatal
  - [ ] Test counts in the job summary
  - [ ] Branch protection on `main`: require the `backend` check (a repo admin does this; Antonio)
  - [ ] README: the badge, and what CI does and does not cover (footage tests)
- **Done when:** a test PR with a deliberately failing test is red and cannot be merged; reverted, it goes green; the run takes under 10 minutes with a warm cache.

### BE-31 · One-click deploy to the server, with the smoke test and a production setup

- **Parent:** US-26 · **Assignee:** Razvan Pica · **Estimate:** 3 · **Depends on:** BE-30
- **Description:** a manual "Deploy" workflow that updates the server over SSH, restarts GLOW and runs the smoke test
  against the live address. It also adds a production compose setup, so the server stops running the development
  setup (`--reload`, the repo folder mounted live).
- **Start from:** `.github/workflows/deploy.yml` (new), `docker-compose.yml`, `docker-compose.prod.yml` (new), `Dockerfile`, `scripts/smoke_test.sh`, `docs/deploy.md`, `glow/users.py` and `glow/assign.py` (test accounts kept out of the staff queue)
- **Contract:**
  - Trigger: `workflow_dispatch` (a "Run workflow" button), with a `ref` input (default `main`). One deploy at a time (`concurrency`).
  - Steps:
    1. SSH with the deploy key from GitHub secrets;
    2. note the current commit;
    3. `git fetch` and check out the ref;
    4. `docker compose -f docker-compose.yml -f docker-compose.prod.yml build` on every deploy, then `up -d`.
       *(Changed 2026-12-13, while building it: the first version said "build only when the Dockerfile or
       `requirements.txt` changed". With the code baked into the image (no source mount, below), a deploy that changes
       only `glow/` would then keep running the old code. Docker's layer cache keeps the build cheap: only the
       `COPY glow/ …` layers are rebuilt, unless `requirements.txt` changed.)*
    5. wait for `/health`;
    6. run `scripts/smoke_test.sh https://glow.grosu-development.com`.
  - On failure, the log ends with the previous commit and the exact command to go back to it.
  - *(Added 2026-12-13, after PR #84's review.)* Only reviewed code: the ref must be a commit merged into `main`
    (`main`, a commit or a tag on it; any other branch is refused, exit 3, before any change), because a key that
    deploys any branch equals push access plus root on the server through the docker group; the team can widen it
    later knowingly. The forced command and the deploy logic are installed once outside the repo, owned by root
    (`/usr/local/lib/glow/`), and re-installed by hand when a reviewed PR changes them. The job runs only from `main`
    (`if: github.ref == 'refs/heads/main'`), in the `production` Environment, which holds the secrets and allows only
    `main`. A target older than the production setup is refused; going back to one is a hand procedure.
  - `docker-compose.prod.yml`: uvicorn without `--reload`, the code from the image (no source mount), only `runs/` and `footage/` mounted, and the server's own override for environment switches (`docs/deploy.md` §2).
  - Smoke data: the smoke test's account is marked as a test account (an email pattern, or a flag set by the CLI). Its clips are never assigned to staff and never count for perks or ECHO.
- **Subtasks:**
  - [ ] `docker-compose.prod.yml` (no reload, no source mount) and its section in `docs/deploy.md`
  - [ ] Deploy workflow: SSH secret, previous commit noted, build (layer cache), `up -d`, wait for `/health`, smoke test
  - [ ] One deploy at a time; a clear failure message with the commit to go back to
  - [ ] Smoke test data kept out of the staff queue, perks and ECHO
  - [ ] `docs/deploy.md`: how to deploy from GitHub, how to go back, how to set up the deploy key (Q22)
- **Done when:** a deploy of `main` from the GitHub button passes the smoke test on the live server; a deploy of a deliberately broken commit fails at the smoke test and its log shows how to go back; the smoke clip is not in any staff queue.

---

## 5. Frontend tickets

### Frontend conventions

- One API helper for all new calls: `web/src/shared/api.ts` (FE-01). It sends same-origin cookies, turns
  `{detail, code}` into an `ApiError`, and on `401` remembers the route and goes to `#/login`. The existing
  `backend.ts` moves its `getJson` / `failure` onto it.
- **Mocks:** with `VITE_API_MOCKS=1`, `api.ts` answers from `web/src/shared/mocks/<area>.ts`. Each ticket adds its mocks
  from the backend contract **first**, so it can be built before its endpoint exists. No new dependency.
- Romanian copy for every error `code`, in one map: `web/src/shared/errors.ts`.
- New screens follow the existing look (`Hud` frames, `e.css`) and give the universe a camera shot (`App.tsx` shot map, `web/src/e/universe.ts`).
- The existing "backend unreachable → simulated, labelled 'simulat'" behaviour is kept wherever it exists today.

### Definition of Done (common to every frontend ticket)

1. Built against the mocks first, then checked against the real endpoint.
2. Loading, error and empty states exactly as the story's acceptance criteria say.
3. `npm run build` (tsc + vite) passes; `npm test` (Vitest, from FE-01) covers the logic (mapping, validation, state).
4. **Checked in a real browser** as CLAUDE.md §11 requires: real Chrome at desktop width and at 390 px phone width. Screenshots in the PR (`web/tools/shoot.py` for quick layout checks only).
5. Anything simulated is labelled "simulat". Keyboard reachable; images have alt text; status is not shown by colour alone.

---

### FE-01 · Email and password sign-up and sign-in, session restore, sign-out, role routing

- **Parent:** US-01 · **Assignee:** David Grosu · **Estimate:** 3 · **API:** BE-02
- **Description:** replace the cosmetic phone and code steps of the login screen with email and password (sign in, and
  create an account), restore the session on load, and route staff and fans apart. Also sets up the shared API helper,
  mocks and the test runner every other ticket uses: ship those first, as a small PR.
- **Start from:** `web/src/e/screens/Login.tsx`, `web/src/shared/store.ts`, `web/src/e/App.tsx` (`TopBar`, avatar), `web/src/shared/router.ts`, `web/src/shared/backend.ts` (`failure`, `getJson`), `web/src/shared/data.ts` (`USER`), `web/package.json`
- **Subtasks:**
  - [ ] **First PR:** `web/src/shared/api.ts` + `web/src/shared/mocks/` + `VITE_API_MOCKS` switch + `web/src/shared/errors.ts`
  - [ ] **First PR:** Vitest + Testing Library, `npm test` script
  - [ ] Store: `user: User | null` and `authChecked` replace the `signedIn` flag; `GET /api/me` on app start
  - [ ] Replace the phone and code steps of `Login.tsx` with two modes: "Intră" (email, password) and "Creează cont" (email, password, optional display name, the terms checkbox from FE-16); remove the self-typing "2027" (`Login.tsx:28`)
  - [ ] Inputs with `autocomplete` `email` / `current-password` / `new-password`, a show/hide toggle, and the password rules shown while typing
  - [ ] Error copy: `invalid_email`, `weak_password` (with its reason), `email_taken` (with a link to sign in), `bad_credentials`, `too_many_attempts` (countdown)
  - [ ] "Am uitat parola" link to the reset screen (FE-17)
  - [ ] Apple/Google buttons: disabled, "în curând"
  - [ ] Avatar: initials from the display name or the email (not `USER`); "Ieși" calls `POST /api/auth/logout`
  - [ ] Route guard: staff land on `#/staff` (placeholder until FE-11/FE-12), fans are sent away from `#/staff/*`, and a 401 returns to the same route after sign-in
  - [ ] Backend unreachable (`/health` fails): today's demo login, labelled "mod demo · simulat"
  - [ ] Tests: error mapping, guard, return route, password rules
- **Done when:** sign-up, sign-in, reload, sign-out and a staff sign-in all work against the real backend in Chrome, and a password manager fills the form.

### FE-02 · Upload: festival picker, optional time, real local files

- **Parent:** US-02 · **Assignee:** David Grosu · **Estimate:** 3 · **API:** BE-03
- **Description:** the upload screen sends the festival and the optional time, and shows the event the server resolved
  instead of the hard-coded "DETECTAT" data.
- **Start from:** `web/src/e/screens/Upload.tsx` (`:31` local-file hack, `:61-77` hard-coded chip and facts, `:85` `accept`), `web/src/shared/backend.ts` (`startRun`, `useGlowRun`), `web/src/shared/store.ts`, `web/src/shared/data.ts` (`FESTIVALS`, `SET`, `GALLERY`), `web/src/e/screens/Studio.tsx`, `web/src/e/App.tsx` (`SkinSwitch`)
- **Subtasks:**
  - [ ] Festival picker from `GET /api/festivals` (fallback `FESTIVALS`). Festivals without an event whose reference is `ready` are disabled, "în curând". Defaults to the current skin, and changing it changes the skin.
  - [ ] `409 no_reference` copy: "Nu avem încă înregistrarea oficială pentru acest moment · încearcă mai târziu" (shown before any upload starts)
  - [ ] "Când ai filmat? (opțional)": date and time in Europe/Bucharest, prefilled from `File.lastModified` and marked "din fișier", with a clear button; validation (future, before 2020)
  - [ ] Local files get their own id (`local-<n>`) instead of reusing `fan_01`; festival, time and file go in the store; Studio reads them
  - [ ] `accept=".mp4,.mov,.m4v,video/mp4,video/quicktime,video/x-m4v"`; type and 1 GB checks before upload
  - [ ] `startRun` sends `festival` and `recorded_at`; show the server's event (201 body, then SSE `event` step) in the chip and in "Ce știe deja GLOW"
  - [ ] Upload progress (XHR, shared helper `web/src/shared/upload.ts`, reused by FE-09); errors with retry; button disabled while uploading
  - [ ] The demo gallery clips keep working (festival `beachplease`)
  - [ ] Tests: validation, request parameters
- **Done when:** a local `.mov` uploads with a chosen festival and time, the studio names the event, and before/after appears; the wrong type and an oversize file are refused before upload.

### FE-03 · My clips from the API, live status, download

- **Parent:** US-03 · **Assignee:** David Grosu · **Estimate:** 3 · **API:** BE-04, BE-05
- **Description:** "Clipurile mele" lists the user's real clips, follows those in progress, opens finished ones and
  downloads them. Adds a "follow an existing run" mode to the studio, which FE-10 reuses.
- **Start from:** `web/src/e/screens/Clips.tsx`, `web/src/e/screens/Result.tsx` (`:60` "Salvează"), `web/src/e/screens/Studio.tsx`, `web/src/shared/backend.ts` (`useGlowRun`), `web/src/shared/data.ts` (`CLIPS` as fallback), `web/src/shared/media.ts`, `web/src/shared/router.ts`, `web/src/e/universe.ts` (clip moons)
- **Subtasks:**
  - [ ] List from `GET /api/clips`: `queued`/`processing` → "În lucru", `finished` + `ok` → "Gata", `failed` → new "Eșuat" badge; filters on these; "Mai multe"
  - [ ] Poll every 5 s while any clip is in progress
  - [ ] Empty state; error state with retry; fallback to placeholder clips labelled "simulat" when the backend is unreachable
  - [ ] Open: in progress → `#/studio/<id>` follows the existing run (new "follow" mode of `useGlowRun`, no upload); finished → `#/result/<id>` with `before_url` / `after_url`; failed → reason + "Încearcă din nou" (`POST /api/runs/{id}/retry`)
  - [ ] "Salvează" → `download_url`, with the iOS hint
  - [ ] Unknown id → "Clipul nu există"
  - [ ] KPI tiles keep their "simulat" label until FE-05
  - [ ] Tests: status mapping, pagination, follow mode
- **Done when:** after a server restart the list still shows the clips; an in-progress clip opened from the list rejoins the live studio; the download plays.

### FE-04 · Link my TikTok post

- **Parent:** US-04 · **Assignee:** Steze Stez · **Estimate:** 2 · **API:** BE-06
- **Description:** on a finished clip, the fan pastes the link of the TikTok post they made themselves. GLOW has no post
  button and never opens TikTok for the fan (team decision Q6). This replaces the fake "Postează pe Instagram" button.
- **Start from:** `web/src/e/screens/Result.tsx` (`:57` the fake button, `:60` "Salvează"), `web/src/shared/api.ts`, `web/src/shared/mocks/`, `web/src/e/e.css`
- **Subtasks:**
  - [ ] Mocks from the BE-06 contract
  - [ ] Replace "Postează pe Instagram" with a "Leagă postarea TikTok" field ("Ai postat clipul? Lipește linkul"), next to "Salvează" (FE-03's download)
  - [ ] Client check: TikTok host plus `/video/`, or a `vm.` / `vt.` short link; extract the URL from pasted share text
  - [ ] Linked card: thumbnail (falls back to our poster when TikTok's image fails), @author, title, "Deschide pe TikTok", "neverificat" tag
  - [ ] Error copy: `not_a_tiktok_video`, `tiktok_video_unavailable`, `already_linked`, `tiktok_unreachable` (retry), `clip_not_finished`
  - [ ] Unlink with confirmation
  - [ ] Hidden in simulated mode and on unfinished clips
  - [ ] Tests: URL extraction cases (full, short, share text, junk)
- **Done when:** a real public TikTok link is linked and unlinked in Chrome; each error shows its copy (forced through mocks); no button anywhere posts or opens TikTok's upload page.

### FE-05 · Post stats panel and real totals

- **Parent:** US-05 · **Assignee:** Steze Stez · **Estimate:** 3 · **API:** BE-07
- **Description:** show the linked post's numbers and trend, and replace the hard-coded totals on "Clipurile mele".
- **Start from:** `web/src/e/screens/Result.tsx` (`:50-56` "ECHO estimează"), `web/src/e/screens/Clips.tsx` (`:31-35` KPI tiles), `web/src/shared/format.ts`, `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-07 contract (simulated and TikTok sources, error, gone)
  - [ ] Stats panel: views, likes, comments, shares, "actualizat acum N min", source label ("TikTok" / "simulat")
  - [ ] Trend sparkline in inline SVG (no chart library)
  - [ ] "Reîmprospătează" with the 429 countdown
  - [ ] States: waiting for the first snapshot, `last_error`, post gone, hidden without posts
  - [ ] KPI tiles from `GET /api/me/stats`, "simulat" when simulated; the "71% văzute complet" tile is hidden (no completion data, Q7)
  - [ ] "ECHO estimează" shows the real number next to the estimate once stats exist
  - [ ] Refetch every 60 s while the panel is open
  - [ ] Tests: formatting, relative time, source label
- **Done when:** with the simulated provider, numbers appear, grow over refreshes and are labelled "simulat" everywhere they show.

### FE-06 · Connect TikTok

- **Parent:** US-06 · **Assignee:** Steze Stez · **Estimate:** 1 · **API:** BE-08
- **Description:** connect, reconnect and disconnect TikTok, and show whether posts are verified.
- **Start from:** `web/src/e/App.tsx` (`TopBar` avatar), `web/src/e/screens/Result.tsx` (stats panel), `web/src/shared/router.ts` (read `?tiktok=` after the hash)
- **Subtasks:**
  - [ ] "Conectează TikTok", hidden when `me.tiktok.available` is false, navigates the page to `/api/tiktok/connect`
  - [ ] Return handling: `tiktok=connected` / `cancelled` / `error&reason=…` → toast with Romanian copy
  - [ ] Connected "@handle"; expired → "Reconectează"; disconnect with confirmation
  - [ ] Post card "verificat" / "neverificat" with its reason
  - [ ] Tests: query parsing
- **Done when:** the full round trip works with the team's sandbox TikTok account in Chrome.

### FE-07 · Perks as a constellation: unlocked stars, progress, codes

- **Parent:** US-07 · **Assignee:** Steze Stez · **Estimate:** 3 · **API:** BE-09
- **Description:** the "Perks" screen as a game board: every perk is a star on the festival's sky. Unlocked stars shine, and
  locked stars show their progress. Tapping a star opens its details: a digital perk (already active) or a festival-perk
  code. Licu and the levels come from US-19 (FE-18, FE-19).
- **Start from:** `web/src/shared/router.ts` (new `perks` route), `web/src/e/App.tsx` (nav item, universe shot, badge in the top bar), `web/src/e/screens/Perks.tsx` (new), `web/src/e/universe.ts` (the star look), `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-09 contract (digital, festival, DEMO, locked with progress)
  - [ ] Route `#/perks` and nav item "Perks"
  - [ ] Constellation: one star per perk on the festival's sky; unlocked stars lit, locked stars dim with a progress ring; DEMO stars dashed
  - [ ] Star details: a digital perk shows what it does and that it is already active ("bandă prioritară până la …"); a festival perk shows the code with copy, how and where to use it, "DEMO", or "folosit" once redeemed (US-16)
  - [ ] Locked progress in text and as a ring (nights, views); views-based perks say "necesită TikTok conectat" while the stats are not verified
  - [ ] Badges from `/api/me` in the top bar and on the fan's clips
  - [ ] List view of the same perks, for the keyboard and screen readers
  - [ ] Empty state; "Perks în curând" when the festival has no catalogue; loading and error
  - [ ] Tests: mapping perks to stars, progress text
- **Done when:** in Chrome (desktop and 390 px), linking a first post (mocks, then the real API) lights its star and shows the badge; a DEMO perk is dashed; a redeemed code shows "folosit"; the list view shows the same data.

### FE-08 · Create or join a crew

- **Parent:** US-08 · **Assignee:** David Grosu · **Estimate:** 3 · **API:** BE-10
- **Description:** the crew list, creating a crew, sharing its invite, and the join screen behind the invite link.
- **Start from:** `web/src/shared/router.ts` (new `crew`, `join` routes), `web/src/e/App.tsx` (nav, shots), `web/src/e/screens/Crew.tsx` (new), `web/src/e/screens/Join.tsx` (new), `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-10 contract
  - [ ] `#/crew`: my crews, empty state, "Crew nou", "Am un cod"
  - [ ] Create form: name (1–40 characters), festival → `POST /api/groups`
  - [ ] Share the invite: Web Share API, falling back to copying the link or code
  - [ ] `#/join/<code>`: preview, the consent line ("videoclipurile din crew sunt văzute de membri"), "Intră în crew". Signed-out users sign in first and come back (FE-01 return route)
  - [ ] Error copy: `bad_invite`, `group_full`, `already_member` (opens the crew), `bad_name`
  - [ ] Leave with confirmation (with an extra warning for the owner)
  - [ ] Tests
- **Done when:** two browsers (two test users) create and join the same crew through the invite link.

### FE-09 · Crew page: drop videos, shared timeline

- **Parent:** US-09 · **Assignee:** David Grosu · **Estimate:** 3 · **API:** BE-11
- **Description:** the crew's page, where members drop their videos and see them placed on the concert timeline.
- **Start from:** `web/src/e/screens/CrewGroup.tsx` (new), `web/src/shared/upload.ts` (from FE-02), `web/src/e/screens/Upload.tsx` (drag-and-drop pattern), `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-11 contract (waiting, syncing, placed, not placed, overlaps)
  - [ ] `#/crew/<id>`: members, a drop zone for several files, and a file picker
  - [ ] Progress, errors and retry per file; type and size checks before upload
  - [ ] Clip list: poster, member, duration, status ("În așteptare" / "Se sincronizează" / "Plasat" / "Nu l-am găsit în concert"), preview, delete own
  - [ ] Timeline: one bar per clip on the concert time, overlaps highlighted, plus a text summary ("3 clipuri se suprapun 00:12–00:24")
  - [ ] Poll the timeline every 3 s while a clip is waiting or syncing
  - [ ] "Faceți clipul crew-ului" enabled from `can_combine`, otherwise `why_not` is shown
  - [ ] Empty state; the 20-clip limit message
  - [ ] Tests: timeline layout maths, status mapping
- **Done when:** dropping `fan_01`…`fan_04` from two accounts shows four placed bars with the right overlaps.

### FE-10 · "Make our clip": crew edit in the studio, and its result

- **Parent:** US-10 · **Assignee:** David Grosu · **Estimate:** 2 · **API:** BE-13
- **Description:** start a crew edit, watch it in the studio with CREW in place of POW, then show the result with the friends' angles.
- **Start from:** `web/src/e/screens/CrewGroup.tsx`, `web/src/e/screens/Studio.tsx`, `web/src/shared/backend.ts` (follow mode from FE-03), `web/src/shared/data.ts` (`PIPELINE`, `AGENTS.crew`), `web/src/shared/pipeline.ts`, `web/src/e/core/CoreStudio.tsx`, `web/src/e/screens/Result.tsx`
- **Subtasks:**
  - [ ] The button calls `POST /api/groups/{id}/runs`, then the studio follows that run id. On `409 crew_run_in_progress`, follow the returned id.
  - [ ] Studio pipeline SYNC → SENT → CREW → HOOK when the clip's `kind` is `crew`
  - [ ] Result: the friends' angles as small "before" thumbnails next to the "after"; download
  - [ ] Crew page: "Clipurile crew-ului", every version listed
  - [ ] Error and retry
  - [ ] Tests: pipeline mapping for `crew`
- **Done when:** a crew edit of the synthetic phones plays in the result screen in Chrome, and the other member sees and downloads it.

### FE-11 · Staff dashboard: "Ce funcționează"

- **Parent:** US-11 · **Assignee:** Steze Stez · **Estimate:** 5 · **API:** BE-14
- **Description:** the ECHO panel for the content team: which edit types perform, from real or clearly labelled simulated data.
- **Start from:** `web/src/shared/router.ts` (staff routes), `web/src/e/App.tsx` (staff nav), `web/src/e/screens/staff/Insights.tsx` (new), `web/src/shared/data.ts` (hard-coded ECHO lines such as "+38% vizualizări (simulat)"), `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-14 contract (simulated, real-empty, low-sample groups)
  - [ ] `#/staff/insights` (staff only) and the staff navigation
  - [ ] Source switch (real / simulated) and festival filter
  - [ ] One horizontal bar chart per dimension: median views (shares as a toggle), `n` on every bar, low-sample groups greyed; inline SVG, no chart library
  - [ ] Headline sentence in Romanian built from `headline`; a "SIMULAT" badge on it and on every chart when simulated
  - [ ] Empty state for real data that links to the simulated view; loading and error
  - [ ] Accessibility: every value also in text, plus a table view
  - [ ] Where the app shows ECHO's hard-coded claims, show the computed headline instead, or keep them labelled simulated
  - [ ] Tests: headline text, number formatting
- **Done when:** with the simulated dataset, the charts match the endpoint's numbers (checked for one dimension) and every view says "SIMULAT"; a fan account cannot open the route.

### FE-12 · Staff review queue: my share of GLOW clips

- **Parent:** US-12 · **Assignee:** Steze Stez · **Estimate:** 5 · **API:** BE-15
- **Description:** each staff member sees the GLOW clips assigned to them (an equal share, assigned automatically), and
  approves or rejects them for reposting. There is no fan-side toggle: the terms cover reuse (team decision Q10).
- **Start from:** `web/src/e/screens/staff/Queue.tsx` (new), `web/src/e/screens/Result.tsx` (extract the before/after pair into `web/src/e/BeforeAfter.tsx`), `web/src/shared/router.ts`, `web/src/e/App.tsx`, `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-15 contract
  - [ ] `#/staff/clips` "De revizuit": my clips with status and festival filters, the `open_count` counter, "Mai multe"
  - [ ] Clip view: `BeforeAfter` (shared with Result), download, the fan's label and TikTok @handle for credit, approve / reject with a note
  - [ ] Optimistic update with rollback on error
  - [ ] Workload view from `GET /api/staff/workload` (how many each colleague has open and reviewed)
  - [ ] Empty state: "Niciun clip de revizuit · totul e la zi"
  - [ ] Tests: optimistic update and rollback, filters, counter
- **Done when:** with 3 staff accounts, each sees only their share, approving updates the counter, and the workload view shows even shares (checked in Chrome).

### FE-13 · Follow TikToks made without GLOW, and the staff comparison

- **Parent:** US-13 · **Assignee:** David Grosu · **Estimate:** 2 · **API:** BE-16
- **Description:** on "Clipurile mele", a fan follows a TikTok they posted without GLOW, and GLOW follows its stats. These
  posts are for analysis only: no comparison for fans, no perks (team decision Q15). Staff see the comparison on the dashboard.
- **Start from:** `web/src/e/screens/Clips.tsx` (filters), the stats panel from FE-05, `web/src/e/screens/staff/Insights.tsx` (from FE-11), `web/src/shared/api.ts`, `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-16 contract
  - [ ] "Urmărește un TikTok": paste the link and pick the festival; reuse FE-04's URL check and error copy
  - [ ] "Postări fără GLOW" filter and cards on "Clipurile mele": "fără GLOW" tag, TikTok thumbnail, latest numbers; opening one shows FE-05's stats panel
  - [ ] "Nu mai urmări" with confirmation
  - [ ] Staff dashboard card from `GET /api/staff/insights/origin` (agree the layout with Steze, who owns FE-11)
  - [ ] Empty, loading and error states
  - [ ] Copy for `already_tracked` and the 50-post limit
  - [ ] Tests: filter mapping, comparison card text
- **Done when:** a TikTok made without GLOW is followed in Chrome and its stats update; it never appears in perk progress; a staff account sees the comparison card.

### FE-14 · Staff: events and reference recordings

- **Parent:** US-14 · **Assignee:** Steze Stez · **Estimate:** 3 · **API:** BE-17
- **Description:** staff create events and upload each event's long reference recording, then watch it being processed
  until it is ready for fans.
- **Start from:** `web/src/e/screens/staff/Events.tsx` (new), `web/src/shared/upload.ts` (XHR upload with progress, from FE-02), `web/src/shared/router.ts`, `web/src/e/App.tsx` (staff nav), `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-17 contract (every reference status)
  - [ ] `#/staff/events`: events per festival with their reference status
  - [ ] Create / edit an event: festival, stage, night, start and end (Europe/Bucharest), optional set list; `event_overlap` and validation errors
  - [ ] Reference upload: file picker (video or audio), recording start time, progress bar for files of several GB, restart after a broken upload
  - [ ] Processing status, polled every 5 s until "gata" or "eroare" (with its reason and a retry)
  - [ ] Replace a reference, with a confirmation that explains what changes
  - [ ] Tests: status mapping, form validation
- **Done when:** a staff account creates an event and uploads the synthetic `stage_cam.mp4` in Chrome, sees it reach "gata", and a fan can then upload for that event.

### FE-15 · Staff: validate and redeem perk codes

- **Parent:** US-16 · **Assignee:** Steze Stez · **Estimate:** 2 · **API:** BE-19
- **Description:** a simple screen for gates and stands: type a code, see whether it is valid, redeem it once.
- **Start from:** `web/src/e/screens/staff/Redeem.tsx` (new), `web/src/shared/router.ts`, `web/src/e/App.tsx`, `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-19 contract
  - [ ] `#/staff/redeem`: a big code field (case-insensitive, paste), "Verifică", the result card (valid / used / DEMO / invalid)
  - [ ] "Folosește" with a confirmation; `already_used` and `demo_code` copy
  - [ ] `429` copy ("Prea multe verificări · așteaptă un minut")
  - [ ] Works one-handed at phone width (large touch targets)
  - [ ] Tests
- **Done when:** a code is checked and redeemed on a phone-width Chrome; redeeming it again shows "Folosit deja la …".

### FE-16 · Terms at sign-up, the terms page, and new versions

- **Parent:** US-17 · **Assignee:** David Grosu · **Estimate:** 2 · **API:** BE-20
- **Description:** the sign-up form carries the terms' summary and an "Accept termenii" checkbox. When the terms change, the
  fan sees the new version at the next sign-in and accepts it before using GLOW. The terms page is always reachable.
- **Start from:** `web/src/e/screens/Terms.tsx` (new), `web/src/e/screens/Login.tsx` (the sign-up form), `web/src/e/App.tsx` (guard and menu link), `web/src/shared/store.ts`, `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-20 contract (draft text, new version)
  - [ ] `#/terms`: the summary on top ("Orice clip făcut de GLOW poate fi folosit de festival, cu creditare"), then the full text; a "draft" banner while `draft` is true
  - [ ] The terms checkbox and summary in FE-01's sign-up form; its version is sent with the sign-up
  - [ ] After sign-in, whenever `accepted_version` ≠ `current_version`: show the terms with "Accept"; nothing else opens until accepted
  - [ ] `403 terms_not_accepted` from any upload opens the terms
  - [ ] Links to the terms from the menu and the sign-in screen
  - [ ] Tests: the guard, a version change asks again
- **Done when:** an account cannot be created without ticking the terms; after a new terms version, the next sign-in shows it before anything else (checked in Chrome).

### FE-17 · Forgot-password and reset screens

- **Parent:** US-18 · **Assignee:** David Grosu · **Estimate:** 2 · **API:** BE-21
- **Description:** "Am uitat parola" sends a reset link; the link opens a screen where the fan sets a new password and is signed in.
- **Start from:** `web/src/e/screens/Login.tsx` (the "Am uitat parola" link), `web/src/e/screens/ResetPassword.tsx` (new), `web/src/shared/router.ts` (new route `#/reset/<token>`), `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-21 contract
  - [ ] "Am uitat parola": an email field, and always the same confirmation message
  - [ ] `#/reset/<token>`: new password with the rules shown while typing, show/hide toggle
  - [ ] Expired or used link: "Linkul a expirat · cere altul", with a link back to the request form
  - [ ] After a reset, the fan is signed in and lands on "Clipurile mele"
  - [ ] Tests
- **Done when:** with the console mail provider, the link printed by the server opens the reset screen in Chrome, sets a new password and signs in; an old link shows the expired message.

### FE-18 · Licu, GLOW's mascot: the character and its moods

- **Parent:** US-19 · **Assignee:** David Grosu · **Estimate:** 3 · **API:** none (reads the app's state; BE-09 through FE-07)
- **Description:** draw Licu, the firefly mascot, as an SVG and build one reusable component with its moods, its speech
  bubble and the places it appears. Licu appears across the fan's screens, which is David's area.
- **Start from:** `web/src/e/Licu.tsx` (new), `web/src/shared/licu-copy.ts` (new, every line Licu says), `web/src/e/screens/Clips.tsx`, `web/src/e/screens/Perks.tsx` (FE-07), `web/src/e/screens/Result.tsx`, `web/src/e/App.tsx` (settings menu), `web/src/e/e.css`, `gsap` (already in `web/package.json`)
- **Subtasks:**
  - [ ] Draw Licu as an original SVG in layers (body, wings, tail light, eyes) plus the two festival accessories; the team approves the look before animating (Q20)
  - [ ] `<Licu mood size skin glow />` component; moods: idle, happy, celebrating, thinking, sleepy, pointing, "simulat" sign; GSAP animations
  - [ ] The tail light's brightness follows the glow level (from FE-19)
  - [ ] Speech bubble: at most 80 characters, every line in `licu-copy.ts`, shown in an `aria-live` region; Licu itself `aria-hidden`
  - [ ] Places: the perks screen, the empty states (Clipurile mele, Perks, Crew), 3 first-run tips after sign-up, and the result screen's "Leagă postarea ca să-ți urmăresc vizualizările"; never on staff screens, never over the studio's agents or the before/after videos
  - [ ] "Ascunde-l pe Licu" setting (stored in `localStorage`, wrapped in try/catch)
  - [ ] `prefers-reduced-motion`: still poses only; SVG under 30 KB; no WebGL
  - [ ] Tests: which app event gives which mood, every line ≤ 80 characters
- **Done when:** Licu appears in every listed place in Chrome (desktop and 390 px) with the right mood; reduced motion shows still poses; hiding Licu leaves every screen working.

### FE-19 · Glow levels, tonight's quests, unlock celebration and share card

- **Parent:** US-19 · **Assignee:** Steze Stez · **Estimate:** 3 · **API:** BE-09 (through FE-07)
- **Description:** the game layer on top of the perks: a glow level, up to 3 quests for tonight, a one-time celebration per
  unlocked perk, and a story-sized share card. Everything is computed in the app from BE-09's data, so no backend work
  is needed.
- **Start from:** `web/src/shared/glow.ts` (new: levels and quests), `web/src/e/screens/Perks.tsx` (FE-07), `web/src/e/Licu.tsx` (FE-18), `web/src/e/Celebration.tsx` (new), `web/src/shared/shareCard.ts` (new, canvas), `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Glow level from the unlocked, non-DEMO perks: Scânteie → Licurici → Stea → Supernova (thresholds in one config, placeholders for the team); DEMO perks never count; the level never goes down
  - [ ] "Misiunile serii": at most 3 quests from locked perks the fan can act on (`first_post`, `nights`, `crew_edit`); `staff_pick` shown as a "surpriză" with no task; views quests only when TikTok is connected
  - [ ] Unlock celebration: Licu celebrates and the star lights up, once per perk (last seen ids in `localStorage`, wrapped in try/catch); several perks in one celebration; skippable; static with reduced motion
  - [ ] Share card: a 1080×1920 PNG drawn on canvas (Licu, the badge, the festival's name and colours, "făcut cu GLOW"); Web Share API with the file, download as fallback; "DEMO" watermark on DEMO perks
  - [ ] Guardrails in code review: no random rewards, no lost streaks, no countdowns, no leaderboard, no notifications
  - [ ] Tests: level and quest calculation, one celebration per perk, the watermark on DEMO cards
- **Done when:** in Chrome (desktop and 390 px), linking a first post (mocks, then the real API) raises the level, shows the celebration once, and "Distribuie" downloads or shares a card with the right badge; a DEMO perk's card carries the watermark.

### FE-20 · Show GLOW's planning step and "De ce așa" (why this edit)

- **Parent:** US-21 · **Assignee:** Steze Stez · **Estimate:** 2 · **API:** BE-23 (the SSE `plan` step; `planner.json` through the run's files)
- **Description:** in the studio, GLOW's planning appears as its own step after HOOK. On the result screen, the fan sees
  2–4 short reasons for the edit, from the LLM or from the rules.
- **Start from:** `web/src/shared/pipeline.ts` (the studio script), `web/src/e/core/CoreStudio.tsx`, `web/src/shared/backend.ts` (events and files), `web/src/e/screens/Result.tsx`, `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks: a `plan` step and `planner.json` with `used: "llm"`, with `used: "rules"`, and with no file (older runs)
  - [ ] Studio: a GLOW "planifică montajul" step between HOOK and the render, with its one-line result
  - [ ] Result: "De ce așa" with 2–4 reasons; a small "plan din reguli" note when the rules planned it
  - [ ] Simulated mode keeps today's labelled behaviour
  - [ ] Tests: step mapping, reasons with and without the LLM
- **Done when:** in Chrome (desktop and 390 px), a live run shows the planning step and the reasons; a run without the LLM shows the rules' reasons and the note.

### FE-21 · Staff: make a CHOIR clip for an event

- **Parent:** US-22 · **Assignee:** Steze Stez · **Estimate:** 3 · **API:** BE-24
- **Description:** a staff screen to pick an event and a part of the concert, see the coverage, start a CHOIR run,
  follow it in the studio, and see the result with its credits.
- **Start from:** `web/src/e/screens/staff/` (new `Choir.tsx`), `web/src/shared/router.ts`, `web/src/shared/pipeline.ts` (a CHOIR pipeline: SYNC → SENT → CHOIR → HOOK), `web/src/e/screens/Studio.tsx`, `web/src/e/screens/Result.tsx` (the existing CHOIR result), `web/src/shared/data.ts` (the placeholder CHOIR clip), `web/src/shared/mocks/`
- **Subtasks:**
  - [ ] Mocks from the BE-24 contract
  - [ ] `#/staff/choir`: event picker, part (set-list sections or times), live coverage ("5 telefoane acoperă refrenul")
  - [ ] Start, then follow the run in the studio with the CHOIR pipeline; follow an existing run on `choir_run_in_progress`
  - [ ] Result: the clip, the credits list, download; the event's CHOIR list
  - [ ] Remove the `completion` value from the placeholder CHOIR clip in `data.ts` (team decision Q7)
  - [ ] Tests
- **Done when:** in Chrome (desktop and 390 px), a staff account makes a CHOIR clip of the synthetic chorus, follows it live, and downloads it with its credits.

### FE-22 · Staff dashboard: "ECHO recomandă", apply and revert

- **Parent:** US-24 · **Assignee:** Steze Stez · **Estimate:** 3 · **API:** BE-27
- **Description:** on the staff dashboard, ECHO's proposal as plain sentences with evidence, an "Aplică" button, the
  active settings, the history and "Revino".
- **Start from:** `web/src/e/screens/staff/Insights.tsx`, `web/src/shared/mocks/`, `web/src/shared/api.ts`
- **Subtasks:**
  - [ ] Mocks from the BE-27 contract (real, simulated, not enough data)
  - [ ] "ECHO recomandă": one card per setting, with its sentence, the groups compared and n; "SIMULAT" when simulated
  - [ ] "Aplică" with a confirmation; the active settings; the history with who applied what and when; "Revino"
  - [ ] `not_enough_data` copy
  - [ ] Tests
- **Done when:** in Chrome, a staff account generates a simulated proposal, applies it, sees it active and labelled SIMULAT, and reverts it.

### FE-23 · Backup playback on stage, labelled "înregistrare de rezervă"

- **Parent:** US-25 · **Assignee:** Steze Stez · **Estimate:** 2 · **API:** none (`demo/backups.json` and the backup files, served next to the app)
- **Description:** when a run fails or the backend cannot be reached during the demo, the app plays the real backup of
  that step instead of the placeholder media, always labelled as a backup.
- **Start from:** `web/src/shared/backend.ts` (the simulated fallback), `web/src/shared/media.ts`, `web/src/e/screens/Result.tsx`, `web/src/e/core/CoreStudio.tsx`, `web/public/media/`
- **Subtasks:**
  - [ ] Read `backups.json`; map each demo step (solo, CREW, CHOIR) to its backup
  - [ ] In the fallback, play the backup and replay its JSON in the studio; label "înregistrare de rezervă" everywhere it shows
  - [ ] Keep the placeholder media when there are no backups
  - [ ] Tests: fallback picks the right backup; the label always shows
- **Done when:** in Chrome, with the backend stopped, each demo step plays its real backup with the label, and with no backups the placeholder still works.

### FE-24 · CI for the web app: type check, build and tests on every PR

- **Parent:** US-26 · **Assignee:** Steze Stez · **Estimate:** 1 · **API:** none
- **Description:** a GitHub Actions job that installs the web app's dependencies (cached) and runs the type check, the
  production build and the Vitest tests on every pull request and push to `main`.
- **Start from:** `.github/workflows/web.yml` (new), `web/package.json` (`build`: `tsc --noEmit && vite build`; `test`: `vitest run`), `web/package-lock.json`
- **Subtasks:**
  - [ ] Workflow: `npm ci` with the npm cache, in `web/`
  - [ ] `npm run build` and `npm test`; any failure fails the job
  - [ ] Branch protection: also require the `web` check (with BE-30's)
- **Done when:** a test PR with a TypeScript error is red and cannot be merged; fixed, it goes green.

### FE-25 · Design system: tokens, type scale and the shared components

- **Parent:** US-27 · **Assignee:** Steze Stez · **Estimate:** 3 · **API:** none
- **Description:** the foundation every screen will use: tokens for colour, type, spacing, radius and motion, a small
  set of components, and one "simulat" badge, documented on one page.
- **Start from:** `web/src/e/e.css` (603 lines, today's tokens `--bg`, `--ink`, `--acc`…), `web/src/e/core/core.css`, `web/src/main.tsx` (font imports: Archivo, Space Grotesk, JetBrains Mono), `web/src/e/App.tsx` (`Hud`, `SkinSwitch`), `web/src/design/` (new: `tokens.css`, components), `web/package.json`
- **Subtasks:**
  - [ ] Audit with screenshots: every demo screen at 390 px and 1440 px, before any change (kept for the before/after review)
  - [ ] `tokens.css`: palette (background, surface, line, text, muted, accent per skin, success, warning, error), a 6-step type scale, 8-px spacing, radii, motion durations; both festival skins
  - [ ] Two fonts at most (one display, one text; mono only for numbers and times); drop the unused imports
  - [ ] Components: Button (primary, secondary, quiet), Input, Card, Badge, Tabs, EmptyState, Dialog, and the one `SimulatedBadge`
  - [ ] A check (a Vitest test, or a lint script in FE-24's CI) that fails on raw hex colours or pixel font sizes outside `tokens.css`
  - [ ] A short `web/src/design/README.md` with the tokens and components, and when to use each
- **Done when:** the tokens and components are merged with their docs, the check runs, and both skins render the component page correctly in Chrome (screenshots in the PR).

### FE-26 · The fan's demo screens on the design system: sign-in, my clips, upload, studio, result

- **Parent:** US-27 · **Assignee:** Steze Stez · **Estimate:** 5 · **API:** none
- **Description:** rework the screens of the stage demo with the tokens and components: plain panels instead of HUD
  frames, plain copy, one "simulat" badge, the universe only where it serves.
- **Start from:** `web/src/e/screens/Login.tsx`, `Clips.tsx`, `Upload.tsx`, `Studio.tsx`, `Result.tsx`, `Perks.tsx`, `web/src/e/App.tsx` (`TopBar`, `Hud`), `web/src/e/universe.ts` (which screens show it), `web/src/shared/data.ts` (placeholder numbers and ambient lines), `web/src/e/e.css`
- **Subtasks:**
  - [ ] Replace `Hud` frames and kickers with Card and plain headings on these screens; remove text glows, glass blur and decorative gradients
  - [ ] Copy pass in Romanian: no space metaphors ("Orbita ta", "Misiune încheiată"), no all-caps labels, sentence case; placeholder numbers removed or clearly marked
  - [ ] The universe only behind sign-in and the "GLOW it" moment (Q23); a calm surface elsewhere
  - [ ] Every simulated value through `SimulatedBadge`
  - [ ] Layout at 390 px and 1440 px; 44-px touch targets; visible focus; contrast at WCAG AA; reduced motion
  - [ ] Before/after screenshots of each screen for the team's design review
- **Done when:** the five demo screens match the design system in real Chrome at 390 px and 1440 px, the team approved the before/after screenshots, and every existing test still passes.

### FE-27 · The staff screens on the design system

- **Parent:** US-28 · **Assignee:** Steze Stez · **Estimate:** 3 · **API:** none
- **Description:** the staff screens with the same tokens and components: compact lists, tabular numbers, calm charts,
  one "simulat" badge.
- **Start from:** `web/src/e/screens/staff/` (`Queue.tsx`, `Insights.tsx`, `Events.tsx`, `EventForm.tsx`, `ReferenceUpload.tsx`, `Redeem.tsx`, and the CHOIR screen from FE-21), `web/src/design/` (from FE-25)
- **Subtasks:**
  - [ ] Replace HUD frames with Card and Table; tabular figures for numbers; compact rows
  - [ ] Dashboard charts on the token palette, with values in text and the `SimulatedBadge`
  - [ ] Empty, loading and error states with the shared EmptyState
  - [ ] Layout at 1280 px and 390 px; keyboard use, focus, contrast
  - [ ] Before/after screenshots for the team's review
- **Done when:** every staff screen uses the design system in Chrome at 1280 px and 390 px, the team approved the screenshots, and the staff tests still pass.

---

## 6. Assignments and Planka placement

### Who owns what

Each person owns one coherent area, so nobody alternates between unrelated tickets:

- **Antonio Grosu** (backend): **media, clips and agents.** Everything that touches uploads, runs, agents and media files: events and reference recordings, the reference analysis cache, clips, the crew's videos, the CREW agent, ECHO, and the staff queue of clips.
- **Razvan Pica** (backend): **identity and engagement.** Database, email/password sign-in, password reset and roles, terms, TikTok links, stats (also for posts made without GLOW), TikTok connect, perks and their redemption, crew membership.
- **David Grosu** (frontend): **the fan's core flow and crews.** Sign-up, sign-in, password reset and terms, upload, my clips, TikToks followed without GLOW, crew screens, and Licu the mascot, who appears across the fan's screens.
- **Steze Stez** (frontend; "Steze" in Planka): **engagement and staff console.** Linking a TikTok post, stats, TikTok connect, perks constellation, glow levels and quests, staff dashboard, staff queue, events and references, perk redemption.

| Ticket | Points | Antonio Grosu | Razvan Pica | David Grosu | Steze Stez |
| --- | --- | --- | --- | --- | --- |
| BE-01 Database, migrations, errors | 2 | | ✔ | | |
| BE-02 Email/password sign-in, sessions, roles | 3 | | ✔ | | |
| BE-03 Festival + time, reference required | 3 | ✔ | | | |
| BE-04 Runs as owned clips, restarts | 3 | ✔ | | | |
| BE-05 List, detail, download | 2 | ✔ | | | |
| BE-06 Link TikTok post | 3 | | ✔ | | |
| BE-07 Stats snapshots + simulated provider | 3 | | ✔ | | |
| BE-08 TikTok connect + Display API | 5 | | ✔ | | |
| BE-09 Perks: catalogue, rules, digital perks | 5 | | ✔ | | |
| BE-10 Crews: create, join, leave | 2 | | ✔ | | |
| BE-11 Crew videos + timeline | 3 | ✔ | | | |
| BE-12 CREW agent | 5 | ✔ | | | |
| BE-13 Crew runs API | 1 | ✔ | | | |
| BE-14 ECHO features + insights | 3 | ✔ | | | |
| BE-15 Even auto-assignment + review queue | 3 | ✔ | | | |
| BE-16 Follow posts without GLOW + staff comparison | 3 | | ✔ | | |
| BE-17 Events + reference recordings | 5 | ✔ | | | |
| BE-18 Reference analysis cache | 3 | ✔ | | | |
| BE-19 Perk code redemption | 2 | | ✔ | | |
| BE-20 Terms acceptance | 1 | | ✔ | | |
| FE-01 Sign-in, session, roles | 3 | | | ✔ | |
| FE-02 Upload: festival + time | 3 | | | ✔ | |
| FE-03 My clips + download | 3 | | | ✔ | |
| FE-04 Link TikTok post | 2 | | | | ✔ |
| FE-05 Stats panel + totals | 3 | | | | ✔ |
| FE-06 Connect TikTok | 1 | | | | ✔ |
| FE-07 Perks constellation | 3 | | | | ✔ |
| FE-08 Create / join crew | 3 | | | ✔ | |
| FE-09 Crew page + timeline | 3 | | | ✔ | |
| FE-10 Make our crew clip | 2 | | | ✔ | |
| FE-11 Staff dashboard | 5 | | | | ✔ |
| FE-12 Staff queue: my share | 5 | | | | ✔ |
| FE-13 Follow TikToks without GLOW + staff card | 2 | | | ✔ | |
| FE-14 Staff: events + references | 3 | | | | ✔ |
| FE-15 Staff: redeem perk codes | 2 | | | | ✔ |
| FE-16 Terms at sign-up | 2 | | | ✔ | |
| BE-21 Password reset by email | 2 | | ✔ | | |
| BE-22 CHOIR agent (montage) | 5 | ✔ | | | |
| BE-23 LLM planning step (EDL by tool call, fallback to rules) | 5 | ✔ | | | |
| BE-24 CHOIR runs through the API | 3 | | ✔ | | |
| BE-25 EDL official highlight mode | 3 | ✔ | | | |
| BE-26 DIRECTOR agent | 5 | ✔ | | | |
| BE-27 ECHO proposals, apply and revert | 5 | | ✔ | | |
| BE-28 Demo backups, manifest, runbook | 3 | | ✔ | | |
| BE-29 Timings on real footage | 2 | | ✔ | | |
| BE-30 CI for the backend | 2 | | ✔ | | |
| BE-31 One-click deploy + smoke test + production setup | 3 | | ✔ | | |
| FE-17 Forgot-password and reset screens | 2 | | | ✔ | |
| FE-18 Licu, the mascot | 3 | | | ✔ | |
| FE-19 Glow levels, quests, celebration, share card | 3 | | | | ✔ |
| FE-20 Planning step + "De ce așa" | 2 | | | | ✔ |
| FE-21 Staff CHOIR screen | 3 | | | | ✔ |
| FE-22 "ECHO recomandă" on the dashboard | 3 | | | | ✔ |
| FE-23 Backup playback on stage | 2 | | | | ✔ |
| FE-24 CI for the web app | 1 | | | | ✔ |
| FE-25 Design system: tokens, type, components | 3 | | | | ✔ |
| FE-26 Fan demo screens on the design system | 5 | | | | ✔ |
| FE-27 Staff screens on the design system | 3 | | | | ✔ |
| **Total** | **173** | **49** | **49** | **26** | **49** |

Backend 98 points, frontend 75. Antonio and Razvan have 49 each. Frontend cards are Steze's since 12 Dec, so Steze has 23 more than David; FE-26 (the fan's demo screens, David's area) can move to David if he is free.

### Priority and the cut line (24-hour hackathon)

| Order | Stories | Points | Why |
| --- | --- | --- | --- |
| **1 · Must** | US-01, US-17, US-14, US-02, US-03, US-11, US-20, US-21, US-25, US-26 | 66 | The demo flow (CLAUDE.md §10: upload → live agents → before/after) on real accounts. Fans accept the terms, and a staff member uploads the event's reference first, because no fan upload works without one. Plus the ECHO panel the demo script requires. |
| **2 · Should** | US-04, US-05 (simulated provider), US-13, US-15, US-18, US-08, US-09, US-10, US-12, US-22, US-24, US-27, US-28 | 75 | Measurable reach on stage (link + stats, GLOW vs posts without GLOW), speed at scale (cache), CREW (milestone 7), and the staff queue the festival can use right away |
| **3 · Could** | US-06, US-07, US-19, US-16, US-23 | 32 | Need TikTok's sandbox or review (US-06), and the festival's approval of real perks (US-07, US-16). US-19 (Licu) builds on US-07, but Licu alone is a good pitch moment: worth a slot if the Must work is done early. |

- **Must work per person:** Antonio 16 (BE-03, BE-04, BE-05, BE-14, BE-17), Razvan 6 (BE-01, BE-02, BE-20), David 11 (FE-01, FE-02, FE-03, FE-16), Steze 8 (FE-11, FE-14).
- Razvan and Steze then start the Should stories (BE-21, BE-06, BE-07, BE-16; FE-04, FE-05) against the mocks.
- **Watch Antonio's load:** if his Must work runs late, hand BE-14 (ECHO insights, stats aggregation) to Razvan.
- **Build order for the Must backend:** BE-01 → BE-02 → BE-20 (Razvan) in parallel with BE-17 → BE-03 → BE-04 → BE-05 → BE-14 (Antonio).

### Planka placement

| Board | Cards | List |
| --- | --- | --- |
| **User Stories** | US-01 … US-28 (28 cards, unassigned) | **Backlog** |
| **Backend** | BE-01 … BE-31 (31 cards) | **Backlog** |
| **Frontend** | FE-01 … FE-27 (27 cards) | **Backlog** |

- Story cards hold: the story, acceptance criteria (also as card tasks), edge cases, non-functional requirements, out of scope, assumptions and open questions, and a "Tickets" section linking the BE/FE cards.
- Ticket cards hold: the parent story link, priority, estimate, assignee, description, contract, start-from paths, and the common and specific Definition of Done; subtasks as card tasks.
- The boards have no labels, so priority and estimate are at the top of each description.
- New cards go where their dependencies put them; for example, BE-17 goes between BE-02 and BE-03.

### Planka state

Planka was synced with this plan on 2026-12-12 (all story and ticket cards checked one by one against this file).
The team's own additions on the boards (the "In progress", "In Review" and "Done" lists, and notes) are left alone.
US-19, FE-18 and FE-19 (Licu and the gamified perks), the new FE-07, US-20 with BE-22 (CHOIR), and US-21 with BE-23 and FE-20 (the LLM planning step) were added after that sync, the same day; US-22 … US-25 (milestones 7, 9 and 10) US-26 (CI/CD) and US-27 … US-28 (the UI redesign) on 2026-12-13.

---

## 7. Assumptions, open questions and risks

### Assumptions (used in this plan, to confirm or correct)

| # | Assumption |
| --- | --- |
| A1 | Email and password; the email's format is checked, but it is not confirmed in v1 (Q16). Passwords: 8–128 characters, not a common one, hashed with scrypt. |
| A2 | No demo accounts on the server. Local development and tests create their own accounts; the offline laptop fallback keeps today's labelled demo login. |
| A3 | Festival ids are those in `web/src/shared/data.ts`. A time narrows the search to one night and stage; with no time, GLOW tries up to 8 of the festival's events that have a ready reference. |
| A4 | At most 3 clips in progress per fan, to protect the single editing worker. |
| A5 | US-12: every finished, checked GLOW edit is shared out evenly across **all** active staff, not per festival (Q17). |
| A6 | Perks: the catalogue in US-07; digital perks are applied by GLOW; festival perks are codes redeemed by staff (US-16) and stay DEMO until the festival approves them. |
| A7 | Crews: up to 8 members and 20 videos. |
| A8 | Crew videos are new uploads of raw videos (not picked from "Clipurile mele"); crew edits live on the crew page, downloadable by every member. |
| A9 | CREW's soundtrack is the member recording that covers the longest overlap; no official cameras in crew clips (v1). |
| A10 | Stats use a labelled simulated provider until TikTok connect works; real numbers only via TikTok connect (US-06). |
| A11 | SQLite (Python stdlib) is enough for the hackathon and one server. Moving to Postgres is a later decision. |
| A12 | Error responses add a `code` next to the existing `detail` string. |
| A13 | US-11 is "see what works". ECHO changing the edit parameters automatically is a separate, later story. |
| A14 | US-13: fans add their own TikToks made without GLOW (at most 50), with a festival; staff see them only as aggregates. |
| A15 | One reference recording per event (stage and night): a file uploaded by staff during or after the night, video or audio, up to 10 GB. When it has video, it is also the event's stage camera. |
| A16 | The analysis cache works on 30-second chunks of a reference, stored as files on the server's disk. |

### Decided by the team (2026-12-12)

| # | Question | Decision |
| --- | --- | --- |
| Q1 | Real SMS codes or demo codes? | Real sign-in, with **email and password** (not SMS). |
| Q3 | Where does the reference audio come from? | Staff upload a long reference recording per event; without one, no upload; each part of a reference is analysed once (cache). |
| Q5 | TikTok developer app and domain? | No app yet: follow [`docs/tiktok-app-setup.md`](../tiktok-app-setup.md). The team has a domain. |
| Q6 | A post button? | No. The fan posts, then links the post. |
| Q7 | Completion rate? | Hidden everywhere. |
| Q8 | Perks? | GLOW proposes them: the catalogue in US-07. |
| Q10 | Clips assigned to staff, consent? | Every GLOW clip; the terms say any GLOW video may be used; each employee gets an equal share. |
| Q12 | Data retention? | Keep everything indefinitely. |
| Q14 | Planka boards, lists, people? | Checked; Backlog lists created; all four people are on all three boards. |
| Q15 | Posts made without GLOW? | Never count for perks; analysis only. |

### Still open

| # | Question | Blocks |
| --- | --- | --- |
| Q2 | Is the "timestamp" the local time of filming? Is it fine to read the video file's own creation time when the fan leaves it empty? | US-02 |
| Q4 | Is "returned edited" in the app + download enough, or do we also notify the fan (SMS/push) when the edit is ready? | US-03 |
| Q8b | Which festival perks (fast lane, merch discount, charging, front of stage, early-bird code) does the festival approve and fund? | US-07, US-16 |
| Q9 | Crews: official cameras in crew clips? Phone-to-phone sync? Are 8 members / 20 videos right? | US-09, US-10 |
| Q11 | Which edit dimensions does the content team care about (per artist, per caption style, per stage)? | US-11 |
| Q13 | The server has a domain. Who sets up HTTPS, and backups of the SQLite file and of the (large) reference recordings? | US-01, US-06, US-14 |
| Q16 | Which email provider sends the password-reset emails, and who pays? Do we confirm the email at sign-up? Keep or remove the Apple/Google sign-in buttons? | US-01, US-18 |
| Q17 | Is the equal share across all staff, or per festival team? | US-12 |
| Q18 | Will references always be files uploaded during or after the night, or do we later need to ingest a live stream? Who uploads them, and how soon after a set? | US-14 |
| Q19 | Who writes the terms' legal text, including the usage clause? | US-17 |
| Q21 | CHOIR shows many fans' clips on the festival's accounts. Do the terms (US-17) cover using the uploaded clips, not only GLOW's edits, in a CHOIR montage? | US-20 |
| Q22 | CI/CD: who creates the server's deploy user and SSH key and adds it as a GitHub secret? Should deploys stay a manual button during the hackathon (the plan's default), or run on every merge to `main`? | US-26 |
| Q23 | UI redesign: keep the 3D universe behind every screen, or only behind sign-in and the "GLOW it" moment (the plan's proposal)? Who approves the before/after screenshots? | US-27 |
| Q20 | Licu the firefly: does the team like the name and the look (US-19)? Does the festival allow its name and colours on the share cards? | US-19 |

### Risks

| # | Risk | Suggested handling |
| --- | --- | --- |
| R1 | **Keeping data indefinitely.** Under GDPR, personal data should not be kept longer than needed, and people can ask for their data to be deleted. Reference recordings also take gigabytes each. | Ask a lawyer before launch; keep at least a manual deletion process for requests; watch the server's disk. |
| R2 | **Minors.** Terms that let the festival reuse videos of 14–18-year-olds, and draws offered as perks, may need a parent's consent below a certain age. GDPR sets that age between 13 and 16, depending on the country. | Legal check of the terms and the perk catalogue before launch. |
| R3 | **Password guessing and reused passwords** (credential stuffing). | Rate limits per email and per IP, scrypt hashing, refusing common passwords (BE-02); two-factor authentication later if needed. |
| R4 | **TikTok review.** Real fans' stats depend on TikTok's app review, for which TikTok states no review time. The sandbox allows only 10 accounts. | Demo with the team's sandbox accounts; keep the labelled simulated provider. |
| R5 | **Uploading references of several GB** over venue Wi-Fi. | Upload from a wired connection, or copy the file to the server and upload from there. |
