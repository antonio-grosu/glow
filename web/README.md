# GLOW web app (UI prototypes)

```bash
cd web
npm install
npm run media   # renders the synthetic placeholder footage into public/media (~2-3 min, needs ffmpeg + playwright chromium)
npm run dev     # http://127.0.0.1:5173
```

- `tools/footage/` — synthetic concert (Three.js scene + numpy audio) rendered from 9 synced cameras:
  6 fan phones, stage cam, drone, behind-the-artist. Also builds the GLOW edit of `fan_01` (hand-written EDL),
  the CHOIR montage, posters and SENT ground-truth emotion timelines. **All placeholder, labelled as simulated.**
  Swap in the real mini-event footage later with the same file names.
- `src/shared/` — design-independent data (agents, festivals, clips), the simulated agent run
  (`pipeline.ts`: SYNC → SENT → POW → HOOK → render, built from the real SENT/EDL json), router, store, live audio level.
- `tools/shoot.py` — headless screenshots for quick layout checks (final checks in real Chrome:
  headless Chromium is unreliable with WebGL video textures).

Design concepts, one per branch: `design/a-planet`, `design/b-sea-of-lights`, `design/c-the-cut`,
`design/d-exploded-edit`, `design/e-universe`. Screens in every concept: login, my clips, upload, studio (agents at work) and before/after.

**Chosen direction: `design/ae-universe-studio`** — the platform from E (festival universe: login, my clips, upload,
result) with the editing moment from A: "GLOW it" flies the camera into the GLOW star, which becomes A's living
planet (`src/e/core/`), the clip dissolves into it, the agent-moons work, and the edit comes back out into the
result's "after" phone.
