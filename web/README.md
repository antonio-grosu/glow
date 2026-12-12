# GLOW web app (UI prototypes)

```bash
cd web
npm install
npm run media   # renders the synthetic placeholder footage into public/media (~2-3 min, needs ffmpeg + playwright chromium)
npm run dev     # http://127.0.0.1:5173
```

"GLOW it" sends the clip to the backend (`docker compose up` in the repo folder; Vite proxies `/api` and `/health` to
http://127.0.0.1:8000) and the studio follows the agents live. Without a ready backend, and for CHOIR, the studio
replays the placeholder run instead and labels it "simulat".

- `tools/footage/` — synthetic concert (Three.js scene + numpy audio) rendered from 9 synced cameras:
  6 fan phones, stage cam, drone, behind-the-artist. Also builds the GLOW edit of `fan_01` (hand-written EDL),
  the CHOIR montage, posters and SENT ground-truth emotion timelines. **All placeholder, labelled as simulated.**
  Swap in the real mini-event footage later with the same file names.
- `src/shared/` — design-independent data (agents, festivals, clips), the backend client (`backend.ts`: upload, live
  events, results), the agent run as the studio plays it (`pipeline.ts`: SYNC → SENT → POW → HOOK → render, built from
  the agents' results), router, store, live audio level.
- `tools/shoot.py` — headless screenshots for quick layout checks (final checks in real Chrome:
  headless Chromium is unreliable with WebGL video textures).

**UI direction: `design/ae-universe-studio`** — the platform from E (festival universe: login, my clips, upload,
result) with the editing moment from A: "GLOW it" flies the camera into the GLOW star, which becomes A's living
planet (`src/e/core/`), the clip dissolves into it, the agent-moons work, and the edit comes back out into the
result's "after" phone.
