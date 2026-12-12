# GLOW — project context for Claude Code

Read this file fully before doing anything in this repo. It is the single source of truth for what we are building and why.

## 1. What GLOW is (one paragraph)

GLOW is a multi-agent AI system that turns every video a fan films at **Beach, Please!** and **NIBIRU** (two festivals in Costinești, Romania, run by Andrei "Selly" Șelaru) into a clip that looks edited by the festival's own content team, **while keeping the fan's real emotion**. A fan uploads a clip in **GLOW's own app**, a standalone platform (not part of any existing festival app). GLOW, the orchestrator agent, sends the clip through specialised child agents that sync it to the concert, find the emotional peaks, mix in the festival's official cameras (stage, drone) and cut it in the festival's style.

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
- **Result we promise:** more clips posted, more views per clip, festival reach built by its own audience, measurable through the views, completion and shares of the posted clips. Artists also get fan content per song (via CHOIR).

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
| **SYNC** | fan clip audio, official reference audio, set times | offset (seconds) into the official timeline, confidence, artist/song/section | Coarse window from phone timestamp + stage schedule; fine alignment by cross-correlation of audio features (onset envelope / chroma) with scipy; optionally a fingerprint library. |
| **SENT** (sentiment/emotion) | fan clip audio (+ video) | emotion timeline (per 0.5 s: scream, singing, cheering, speech, energy), peak list, audio mix plan (gain automation per segment), speed plan (slow-mo / speed-up per segment) | Audio event classifier (e.g. YAMNet / PANNs: Screaming, Cheering, Singing, Crowd, Speech) + RMS/loudness peaks. Mix plan: fan voice up at screams, concert up at drops, nearby chatter down. Never adds audio. |
| **POW** (point of view) | SYNC offset, SENT peaks, official camera files, style guide | list of cuts: which source, in/out times, speed ramps, transitions | Rules from `style/beachplease_style.md`. Keeps fan POV ≥ 60–70%. Switches on beats/drops. |
| **HOOK** | SENT peaks, draft EDL | reordered EDL with the strongest 1–2 s first + opening text overlay | Pick highest peak, move it to the start, add a short caption. |
| **CREW** | 2+ fan clips of the same moment (friends) | multi-angle EDL | SYNC every clip to the same timeline, then cut between friends' angles. |
| **CHOIR** | many fan clips of the same moment | one clip made from many phones (fast montage or mosaic grid) | SYNC all clips, group by song section, montage on the beat. For the festival's and the artist's accounts. |
| **DIRECTOR** | official camera footage | festival-style highlight clips + a "moment library" POW can use | Highlight detection by crowd-cheer score, audio energy, motion; cut using the style guide. |
| **ECHO** | performance data per clip (views, completion) | updated style/edit parameters | **Simulated** for the demo: mock dataset of past clips with views; simple bandit/regression over edit parameters (cut length, % official footage, hook type). Labelled as simulated. |

## 6. Edit Decision List (EDL) — draft schema

GLOW and the agents communicate through this JSON. The renderer only reads the EDL.

```json
{
  "output": {"width": 1080, "height": 1920, "fps": 30, "max_duration_s": 30},
  "segments": [
    {
      "source": "fan:clip_01.mp4",
      "in_s": 12.4, "out_s": 14.1,
      "speed": 1.0,
      "reason": "hook: scream peak at drop",
      "audio": {"fan_gain_db": 4, "concert_gain_db": 0, "ambient_gain_db": -8}
    },
    {
      "source": "official:drone.mp4",
      "in_s": 3604.2, "out_s": 3605.0,
      "speed": 0.5,
      "reason": "scale shot at drop",
      "audio": {"use": "fan_track_continuous"}
    }
  ],
  "overlays": [{"type": "text", "text": "FE!N — Beach, Please! 2026", "start_s": 0, "end_s": 2}],
  "metrics": {"fan_pov_ratio": 0.68}
}
```

Rule: the audio track of the final clip stays continuous from the fan's recording (re-mixed), even when the picture switches to an official camera. This keeps the clip authentic and in sync.

## 7. Tech stack (suggested, can change)

- Python 3.11, FastAPI backend, CLI scripts first (`python -m glow.run --fan path --official dir`).
- Audio: ffmpeg, librosa, numpy/scipy, an audio event model (YAMNet or PANNs).
- Video: ffmpeg filtergraphs (preferred for speed) or MoviePy; vertical 9:16 output.
- LLM: Claude API with tool calling for GLOW's planning step.
- Frontend: GLOW's own web app (standalone platform): upload page, each agent's progress shown live, before/after player.
- Everything must run locally on a laptop. Target: one 30–60 s fan clip processed in under 2 minutes.

## 8. Repo layout (target)

```
glow/
  agents/   sync.py sent.py pow.py hook.py crew.py choir.py director.py echo.py
  orchestrator.py   # GLOW
  edl.py            # schema + validation
  render.py         # EDL -> mp4
  api.py            # FastAPI
web/                # upload page + live agent view
footage/
  official/         # stage_cam.mp4, high_cam.mp4 (drone stand-in), reference audio
  fans/             # fan_01.mp4 ... (some filmed by friends together, many of the same chorus for CHOIR)
  metadata.json     # set times, songs, camera start times
style/
  beachplease_style.md   # editing rules learned from official Beach, Please! clips
data/
  echo_mock.csv     # simulated performance data for ECHO
demo/
  backup_render.mp4 # pre-rendered backup in case live demo fails
```

`footage/` is test material we film ourselves (a mini-event with a fixed "stage cam", a high "drone" angle and 6–10 phones in the crowd, 60 fps, real reactions, consent from people filmed). Do not commit large video files; use `.gitignore` and keep them local.

## 9. Build order (milestones)

1. Repo skeleton, EDL schema + validator, ffmpeg renderer that renders a hand-written EDL.
2. **SYNC** on our footage (fan clip ↔ official audio), with a debug plot of the alignment.
3. **SENT**: emotion timeline + peaks + audio mix plan.
4. **POW** with the style rules; first full auto-edit of one fan clip.
5. **HOOK**.
6. **GLOW** LLM planning step producing the EDL from agent outputs.
7. **CREW**, then **DIRECTOR**, then **CHOIR**.
8. Web UI: upload → live agent progress → before/after.
9. **ECHO** (simulated) + dashboard.
10. Demo hardening: backup render, timings, fallback paths.

## 10. Demo script (what must work on stage)

1. Upload a shaky raw fan clip in the GLOW web app.
2. The UI shows GLOW dispatching SYNC → SENT → POW → HOOK, each with a one-line result ("SYNC: FE!N, chorus, 01:02:14", "SENT: 3 scream peaks").
3. In under 2 minutes: before/after side by side.
4. CHOIR clip made from all the phones at the same chorus.
5. ECHO panel (simulated) showing which edit styles "perform".
6. A pre-rendered backup exists for every step.

## 11. How to work in this repo

- Work in small, testable steps; after each milestone, run it end-to-end on the real footage.
- Prefer simple, deterministic signal processing first; add ML/LLM only where it clearly improves the result.
- Every agent writes a JSON result to `runs/<run_id>/<agent>.json` so the UI and the LLM can read it and we can debug.
- Write short docstrings; keep code readable for a live code walkthrough with the jury.
- If something in this file conflicts with a new instruction from the team, ask before changing the product principles in section 4.
