# GLOW mascot: the crab

A small Black Sea rock crab (*Pachygrapsus marmoratus*, "crabul de piatră") with its phone up. It scuttles sideways
along the bottom of GLOW's web app, mostly on the Perks page, and celebrates when a perk unlocks. Its name is not
picked yet (Clipu, Sclipici or Licu), so the files are called `glow-crab`.

It is an original character: no festival logo, no ▼ triangle, no pink planet, no existing crab character. The design
brief (silhouette, palette, animations) came from the team's mascot research of 2026-12-12.

## Files

| File | What it is |
| --- | --- |
| `build_crab.py` | Builds everything in Blender from nothing: mesh, materials, rig, actions, export, stills. The source of truth. |
| `inspect_glb.py` | Reads the `.glb` back (plain Python 3) and checks the budget and the loops. The build runs it at the end. |
| `web/public/mascot/glow-crab.glb` | The model the app loads (about 205 KB, about 2.6k triangles, 26 bones, no textures). |
| `web/public/mascot/glow-crab.png` | 256 px transparent still: poster, README image, and the fallback without WebGL. |
| `web/src/e/mascot/` | `Mascot.tsx` (the React overlay) and `stage.ts` (three.js, behaviour, glow). |
| `web/mascot.html` | Preview page: `npm run dev`, then open `/mascot.html` (`?mood=celebrate&bg=light&size=112`). |

![the GLOW crab](../../web/public/mascot/glow-crab.png)

## Rebuild

From the repo root, with Blender 5.2 LTS (CPU only, headless):

```bash
blender -b --factory-startup -P art/mascot/build_crab.py
```

It writes `glow-crab.glb` and `glow-crab.png` into `web/public/mascot/` (a few seconds) and prints the report of
`inspect_glb.py`. It exits with an error if something is over budget or an action is missing. Options, after `--`:

- `--out DIR` writes somewhere else;
- `--stills DIR` also renders 1024 px stills (idle, walk, mid-celebrate) for slides (about 1.5 min);
- `--blend FILE` also saves a `.blend` to look around in Blender (not committed: the script is the source);
- `--no-png` skips the render.

Check a `.glb` on its own: `python3 art/mascot/inspect_glb.py web/public/mascot/glow-crab.glb`.

The mesh, rig and actions come out the same on every run. The exporter writes triangles in a different order each
time, so the `.glb` bytes change even when nothing else does. Commit it only when the model changed.

## How it is built

- **Shape:** a rounded-box shell, about 1.4 times wider than tall, a little narrower at the top. Two eye stalks
  with big ink eyes, two raised claws (the crab's right one bigger, holding the phone), and three pairs of chunky
  walking legs. Everything is placed by named points at the top of the script (`eye`, `claw`, `LEGS`, `phone`).
- **Colours:** seven flat materials from the brief's palette: teal `#19B9A8`, pink `#FF5FA8`, lime `#B6FF3B`,
  cyan `#5CF0FF`, ink `#140C26`, flash white `#FFF7E6`. The pink marble is six thin ribbons lying on the shell,
  so it stays crisp at any size. `glow` (the shell's underside and lower rim) and `flash` are emissive; the app
  draws them unlit and pulses them.
- **Rig:** `root`, `body`, `stalk_l/r` + `eye_l/r` (scaled to blink), `arm`/`fore`/`pincer` per claw, `finger_l`
  (clicks), `flash` (flares), `leg_{l,r}{1,2,3}_{a,b}`. Each part is rigid or blended across one joint.
- **Actions (30 fps):** written as code, posed with two-bone IK in armature space and baked on every frame.
  - `Walk`: 26 frames, 2 beats at 140 BPM, a seamless loop, in place. The legs move in two alternating sets of three
    and land on the beats, the body bobs twice, the eye stalks lag. The phone claw is a gimbal: its wrist stays
    fixed in the world while everything else bounces. Played backwards it walks the other way.
  - `Idle`: 90 frames, a loop: breathing, a blink, a look to each side, a glance at the phone.
  - `Celebrate`: 54 frames, one shot: crouch, hop with both claws up (phone held high, flash flaring), two claw
    clicks at the top, squash, shimmy. It ends in Idle's first pose.
- **Extras for the app** (on the armature node, `glow_*`): `glow_walk_speed` (units per second at 1x, so the app moves
  the crab exactly as fast as its feet), `glow_height`, `glow_stride`, `glow_walk_cycle_s` and `glow_feet` (where each
  foot rests and which set it belongs to, for the glowing footprints).

## In the app

`<Mascot mood={justUnlocked ? 'celebrate' : 'walk'} />`, see the docstring in `web/src/e/mascot/Mascot.tsx`. The app
adds what is cheap in code: toon shading with an ink outline, the pulsing sea glow, a glow puddle under the crab,
the flash halo, glowing footprints and lime sparkles. There is no bloom post-processing.

## Changing the crab

Edit the points or `PALETTE` at the top of `build_crab.py`, rebuild, then check the preview page at 80 px (the size it
must read at) on a dark and a light background. Keep the bone names: the app looks up `root`, `flash` and the three
action names. If you change the stride or the walk length, `glow_walk_speed` follows by itself.
