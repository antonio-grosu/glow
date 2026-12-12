"""Build all PLACEHOLDER media for the GLOW web prototypes into web/public/media/.

  cd web && npm run media            (needs: ffmpeg, playwright + chromium, numpy, scipy)

Steps: synth audio -> render every camera of the synthetic concert (GPU headless Chromium)
-> mux -> SENT ground-truth emotion timelines -> the GLOW edit of fan_01 (hand-written EDL,
same rules as style/beachplease_style.md) -> CHOIR montage -> posters.
Everything here is synthetic and labelled as such; swap in the real mini-event footage later.
"""
import asyncio
import base64
import json
import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

HERE = Path(__file__).resolve().parent
WEB = HERE.parent.parent
OUT = HERE / "out"
MEDIA = WEB / "public" / "media"
sys.path.insert(0, str(HERE))
import audio  # noqa: E402

TL = audio.TL
FPS = TL["fps"]
PORT = 5173
GPU_ARGS = ["--use-gl=angle", "--use-angle=vulkan", "--enable-gpu", "--ignore-gpu-blocklist"]
FONTS = WEB / "node_modules"


def sh(*cmd):
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)


# ------------------------------------------------------------------ audio
def build_audio():
    print("audio: synthesising master, crowd and phone tracks")
    mstr = audio.master()
    crwd = audio.crowd()
    official = mstr * 0.85 + crwd * 0.35
    official /= np.max(np.abs(official)) + 1e-9
    audio.write_wav(OUT / "official.wav", official * 0.9)
    events = {}
    for i, (cam, cfg) in enumerate(TL["cams"].items()):
        if cfg["kind"] != "fan":
            continue
        track, ev = audio.fan_track(cam, cfg, mstr, crwd, seed=100 + i)
        audio.write_wav(OUT / f"{cam}.wav", track)
        events[cam] = ev
    return events


# ------------------------------------------------------------------ video
async def render_cam(browser, cam, cfg):
    page = await browser.new_page(viewport={"width": cfg["w"], "height": cfg["h"]})
    await page.goto(f"http://127.0.0.1:{PORT}/footage.html?cam={cam}")
    await page.wait_for_function("window.__ready === true", timeout=60000)
    n = int(round((cfg["end"] - cfg["start"]) * FPS))
    dst = OUT / f"{cam}_v.mp4"
    ff = subprocess.Popen(["ffmpeg", "-loglevel", "error", "-y", "-f", "image2pipe", "-framerate", str(FPS), "-c:v", "mjpeg", "-i", "-",
                           "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", str(dst)], stdin=subprocess.PIPE)
    t0 = time.time()
    for f in range(n):
        t = cfg["start"] + f / FPS
        data = await page.evaluate(f"window.__renderFrame({t:.5f})")
        ff.stdin.write(base64.b64decode(data.split(",", 1)[1]))
    ff.stdin.close()
    ff.wait()
    await page.close()
    print(f"video: {cam} {n} frames in {time.time() - t0:.0f}s")


async def render_all(cams):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True, args=GPU_ARGS)
        sem = asyncio.Semaphore(3)

        async def one(cam, cfg):
            async with sem:
                await render_cam(browser, cam, cfg)
        await asyncio.gather(*(one(c, cfg) for c, cfg in cams.items()))
        await browser.close()


def mux(cam, cfg):
    wav = OUT / (f"{cam}.wav" if cfg["kind"] == "fan" else "official.wav")
    sh("ffmpeg", "-y", "-i", str(OUT / f"{cam}_v.mp4"), "-ss", f"{cfg['start']:.3f}", "-t", f"{cfg['end'] - cfg['start']:.3f}", "-i", str(wav),
       "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", str(MEDIA / f"{cam}.mp4"))


# ------------------------------------------------------------------ SENT ground truth
def emotion_timeline(cam, cfg, events):
    """Per 0.5 s: energy (real RMS of the phone track) + scream/singing/speech/cheering (from the synth schedule)."""
    from scipy.io import wavfile
    sr, x = wavfile.read(OUT / f"{cam}.wav")
    x = x.astype(np.float32) / 32768
    start, end = cfg["start"], cfg["end"]
    step = 0.5
    bins = []
    rms = []
    t = start
    while t < end - 1e-6:
        seg = x[int(t * sr): int((t + step) * sr)]
        rms.append(float(np.sqrt(np.mean(seg ** 2))) if len(seg) else 0.0)
        t += step
    rmax = max(rms) or 1.0

    def level(kind, a, b):
        v = 0.0
        for e in events:
            if e["type"] != kind:
                continue
            ov = min(b, e["end"]) - max(a, e["start"])
            if ov > 0:
                v = max(v, e["strength"] * min(1.0, ov / (b - a)))
        return round(v, 3)

    for i, r in enumerate(rms):
        a = start + i * step
        bins.append({"t": round(a - start, 2), "energy": round(r / rmax, 3), "scream": level("scream", a, a + step),
                     "singing": level("singing", a, a + step), "speech": level("speech", a, a + step), "cheering": level("cheering", a, a + step)})
    peaks = []
    for e in events:
        if e["type"] in ("scream", "singing") and e["end"] > start and e["start"] < end:
            peaks.append({"type": e["type"], "t": round(max(e["start"], start) - start, 2), "end": round(min(e["end"], end) - start, 2), "strength": e["strength"]})
    peaks.sort(key=lambda p: -p["strength"])
    mix = []
    for e in events:
        if e["type"] == "speech" and e["end"] > start:
            mix.append({"start": round(e["start"] - start, 2), "end": round(e["end"] - start, 2), "ambient_gain_db": -9, "reason": "nearby chatter ducked"})
        if e["type"] == "scream" and e["end"] > start:
            mix.append({"start": round(e["start"] - start, 2), "end": round(e["end"] - start, 2), "fan_gain_db": 4, "reason": "fan's own scream lifted"})
    return {"clip": cam, "duration": round(end - start, 2), "step": step, "bins": bins, "peaks": peaks, "mix_plan": mix,
            "_note": "SIMULATED: synthetic footage, labels come from the generator's event schedule."}


# ------------------------------------------------------------------ overlays rendered with the web fonts
def font_face(family, files):
    return "".join(f"@font-face{{font-family:'{family}';src:url('file://{FONTS / f}') format('woff2');font-weight:100 900;}}" for f in files)


OVERLAY_CSS = font_face("Inter", ["@fontsource-variable/inter/files/inter-latin-wght-normal.woff2", "@fontsource-variable/inter/files/inter-latin-ext-wght-normal.woff2"])


async def render_overlays(items):
    from playwright.async_api import async_playwright
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True)
        for name, html in items:
            pg = await b.new_page(viewport={"width": 720, "height": 1280})
            page_file = OUT / f"overlay_{name}.html"
            page_file.write_text(f"<html><head><meta charset='utf-8'><style>{OVERLAY_CSS} html,body{{margin:0;background:transparent;width:720px;height:1280px;overflow:hidden}}</style></head><body>{html}</body></html>")
            await pg.goto(page_file.as_uri())
            await pg.evaluate("document.fonts.ready")
            await pg.wait_for_timeout(150)
            await pg.screenshot(path=str(OUT / f"{name}.png"), omit_background=True)
            await pg.close()
        await b.close()


CAPTION = "POV: drop-ul la Yeat și tot Costineștiul sare"
CAPTION_HTML = f"""<div style="position:absolute;left:60px;right:60px;top:250px;text-align:center;font-family:Inter;font-weight:750;font-size:46px;line-height:1.18;color:#fff;
letter-spacing:-0.01em;text-shadow:0 2px 14px rgba(0,0,0,.65),0 0 2px rgba(0,0,0,.8)">{CAPTION}</div>"""
WATERMARK_HTML = """<svg style="position:absolute;right:34px;top:40px" width="46" height="40" viewBox="0 0 46 40"><polygon points="2,2 44,2 23,38" fill="#19ff3c"/></svg>
<div style="position:absolute;left:0;right:0;bottom:46px;text-align:center;font-family:Inter;font-weight:600;font-size:17px;letter-spacing:.32em;color:rgba(255,255,255,.55)">EDITED WITH GLOW</div>"""


# ------------------------------------------------------------------ the GLOW edit of fan_01 (hand-written EDL for now)
def glow_edl():
    f = TL["cams"]["fan_01"]
    segs = [  # (source, master_in, master_out, reason)
        ("fan_01", 20.4, 22.0, "HOOK: strongest scream peak, second drop"),
        ("fan_01", 8.2, 10.0, "build-up, the riser"),
        ("drone", 10.0, 10.8, "scale shot at the drop"),
        ("fan_01", 10.8, 13.2, "fan reaction, crowd jumping"),
        ("behind", 13.2, 14.0, "artist POV: the sea of phones"),
        ("fan_01", 14.0, 15.2, "fan sings the chorus"),
        ("stage_cam", 15.2, 16.1, "fan footage blocked -> stage cam"),
        ("fan_01", 16.1, 19.6, "chorus with the whole crowd"),
        ("fan_01", 19.6, 20.4, "break: lights out"),
        ("drone", 20.4, 21.2, "scale shot at the second drop"),
        ("fan_01", 21.2, 24.0, "lands on the fan"),
    ]
    out, pos = [], 0.0
    for src, a, b, why in segs:
        local = (a - f["start"], b - f["start"]) if src.startswith("fan") else (a, b)
        out.append({"source": f"{'fan' if src.startswith('fan') else 'official'}:{src}.mp4", "in_s": round(local[0], 2), "out_s": round(local[1], 2),
                    "at_s": round(pos, 2), "master_in": a, "speed": 1.0, "reason": why,
                    "audio": {"use": "fan_track_continuous", "fan_gain_db": 4 if "scream" in why else 0, "ambient_gain_db": -6}})
        pos += b - a
    fan_t = sum(s["out_s"] - s["in_s"] for s in out if s["source"].startswith("fan"))
    return {"output": {"width": 720, "height": 1280, "fps": FPS, "max_duration_s": 30}, "segments": out,
            "overlays": [{"type": "text", "text": CAPTION, "start_s": 0, "end_s": 1.9}, {"type": "logo", "festival": "beachplease", "start_s": 0, "end_s": round(pos, 2)}],
            "metrics": {"fan_pov_ratio": round(fan_t / pos, 2), "duration_s": round(pos, 2), "cuts": len(out) - 1}}


def render_edl(edl, name):
    parts = []
    for i, s in enumerate(edl["segments"]):
        src = s["source"].split(":")[1].removesuffix(".mp4")
        dst = OUT / f"seg_{name}_{i:02d}.mp4"
        vf = "scale=720:1280,setsar=1" if src.startswith("fan") else "scale=-2:1280,crop=720:1280,setsar=1"
        sh("ffmpeg", "-y", "-ss", f"{s['in_s']:.3f}", "-i", str(OUT / f"{src}_v.mp4"), "-t", f"{s['out_s'] - s['in_s']:.3f}", "-vf", vf, "-r", str(FPS),
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-an", str(dst))
        parts.append(dst)
    lst = OUT / f"{name}_list.txt"
    lst.write_text("".join(f"file '{p}'\n" for p in parts))
    sh("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(OUT / f"{name}_cat.mp4"))
    # audio: the fan's own recording, continuous per segment (master time), never official audio
    from scipy.io import wavfile
    sr, x = wavfile.read(OUT / "fan_01.wav")
    x = x.astype(np.float32) / 32768
    chunks = []
    for s in edl["segments"]:
        a = s["master_in"]
        b = a + (s["out_s"] - s["in_s"])
        c = x[int(a * sr): int(b * sr)].copy()
        fade = int(0.012 * sr)
        c[:fade] *= np.linspace(0, 1, fade)
        c[-fade:] *= np.linspace(1, 0, fade)
        chunks.append(c)
    audio.write_wav(OUT / f"{name}.wav", np.concatenate(chunks))
    dur = edl["metrics"]["duration_s"]
    sh("ffmpeg", "-y", "-i", str(OUT / f"{name}_cat.mp4"), "-i", str(OUT / f"{name}.wav"), "-i", str(OUT / "caption.png"), "-i", str(OUT / "watermark.png"),
       "-filter_complex", "[0:v][3:v]overlay=0:0[w];[w][2:v]overlay=0:0:enable='lt(t,1.9)'[v]", "-map", "[v]", "-map", "1:a",
       "-t", f"{dur:.2f}", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "160k", "-movflags", "+faststart",
       str(MEDIA / f"{name}.mp4"))


# ------------------------------------------------------------------ CHOIR: one clip from many phones
def render_choir():
    phones = ["fan_04", "fan_01", "fan_03", "fan_05", "fan_02", "fan_06"]
    cuts, t, i = [], TL["chorus"][0], 0
    while t < TL["drop2"] - 1e-6:
        cuts.append((phones[i % len(phones)], t, min(t + 2 * audio.BEAT, TL["drop2"])))
        t += 2 * audio.BEAT
        i += 1
    parts = []
    for k, (cam, a, b) in enumerate(cuts):
        cfg = TL["cams"][cam]
        dst = OUT / f"choir_{k:02d}.mp4"
        sh("ffmpeg", "-y", "-ss", f"{a - cfg['start']:.3f}", "-i", str(OUT / f"{cam}_v.mp4"), "-t", f"{b - a:.3f}", "-vf", "scale=720:1280,setsar=1", "-r", str(FPS),
           "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", "-an", str(dst))
        parts.append(dst)
    # finale: 3x2 mosaic of every phone at the second drop
    ins = []
    for cam in phones:
        cfg = TL["cams"][cam]
        ins += ["-ss", f"{TL['drop2'] - cfg['start']:.3f}", "-t", "2.0", "-i", str(OUT / f"{cam}_v.mp4")]
    tiles = "".join(f"[{j}:v]scale=240:426,setsar=1[t{j}];" for j in range(6))
    grid = f"{tiles}[t0][t1][t2][t3][t4][t5]xstack=inputs=6:layout=0_0|240_0|480_0|0_426|240_426|480_426,pad=720:1280:0:(1280-852)/2:black[v]"
    sh("ffmpeg", "-y", *ins, "-filter_complex", grid, "-map", "[v]", "-r", str(FPS), "-c:v", "libx264", "-preset", "medium", "-crf", "18", "-pix_fmt", "yuv420p", str(OUT / "choir_grid.mp4"))
    parts.append(OUT / "choir_grid.mp4")
    (OUT / "choir_list.txt").write_text("".join(f"file '{p}'\n" for p in parts))
    sh("ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", str(OUT / "choir_list.txt"), "-c", "copy", str(OUT / "choir_cat.mp4"))
    dur = TL["drop2"] + 2.0 - TL["chorus"][0]
    sh("ffmpeg", "-y", "-i", str(OUT / "choir_cat.mp4"), "-ss", f"{TL['chorus'][0]:.3f}", "-t", f"{dur:.3f}", "-i", str(OUT / "official.wav"), "-i", str(OUT / "watermark.png"),
       "-filter_complex", "[0:v][2:v]overlay=0:0[v]", "-map", "[v]", "-map", "1:a", "-c:v", "libx264", "-preset", "medium", "-crf", "19", "-pix_fmt", "yuv420p",
       "-c:a", "aac", "-movflags", "+faststart", str(MEDIA / "choir.mp4"))
    return {"phones": phones, "cuts": [{"source": c, "master_in": a, "master_out": b} for c, a, b in cuts], "finale": "3x2 mosaic at the second drop", "duration_s": round(dur, 2)}


def posters(names_times):
    for name, t in names_times:
        sh("ffmpeg", "-y", "-ss", f"{t:.2f}", "-i", str(MEDIA / f"{name}.mp4"), "-frames:v", "1", "-q:v", "3", str(MEDIA / f"{name}.jpg"))


def compress_all():
    """Final web encode: light denoise (the synthetic grain is incompressible) + capped bitrate."""
    from concurrent.futures import ThreadPoolExecutor

    def one(p):
        tmp = p.with_suffix(".tmp.mp4")
        sh("ffmpeg", "-y", "-i", str(p), "-vf", "hqdn3d=1.5:1.5:6:6", "-c:v", "libx264", "-preset", "slow", "-crf", "24", "-maxrate", "4M", "-bufsize", "8M",
           "-pix_fmt", "yuv420p", "-c:a", "copy", "-movflags", "+faststart", str(tmp))
        tmp.replace(p)
    with ThreadPoolExecutor(3) as ex:
        list(ex.map(one, sorted(MEDIA.glob("*.mp4"))))


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    MEDIA.mkdir(parents=True, exist_ok=True)
    reuse = "--reuse" in sys.argv
    only = {a for a in sys.argv[1:] if not a.startswith("--")}
    import urllib.request
    try:  # reuse a running dev server (Vite 8 allows one per project)
        urllib.request.urlopen(f"http://127.0.0.1:{PORT}/footage.html", timeout=2)
        vite = None
    except Exception:
        vite = subprocess.Popen(["npx", "vite", "--port", str(PORT), "--strictPort"], cwd=WEB, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        time.sleep(3)
    try:
        events = build_audio()
        cams = {c: cfg for c, cfg in TL["cams"].items() if (not only or c in only) and not (reuse and (OUT / f"{c}_v.mp4").exists())}
        asyncio.run(render_all(cams))
    finally:
        if vite:
            vite.terminate()
    for cam, cfg in TL["cams"].items():
        mux(cam, cfg)
        if cfg["kind"] == "fan":
            (MEDIA / f"{cam}.sent.json").write_text(json.dumps(emotion_timeline(cam, cfg, events[cam]), indent=1))
    asyncio.run(render_overlays([("caption", CAPTION_HTML), ("watermark", WATERMARK_HTML)]))
    edl = glow_edl()
    render_edl(edl, "glow_fan_01")
    (MEDIA / "glow_fan_01.edl.json").write_text(json.dumps(edl, indent=1, ensure_ascii=False))
    choir = render_choir()
    (MEDIA / "choir.json").write_text(json.dumps(choir, indent=1))
    posters([("fan_01", 9.4), ("fan_02", 9.1), ("fan_03", 8.7), ("fan_04", 0.6), ("fan_05", 8.9), ("fan_06", 9.2),
             ("stage_cam", 16.0), ("drone", 11.0), ("behind", 15.0), ("glow_fan_01", 0.5), ("choir", 7.0)])
    compress_all()
    manifest = {"_note": "SIMULATED placeholder media from the synthetic concert (web/tools/footage).", "timeline": {k: v for k, v in TL.items() if k != "cams"},
                "clips": {c: {"kind": cfg["kind"], "w": cfg["w"], "h": cfg["h"], "start": cfg["start"], "end": cfg["end"]} for c, cfg in TL["cams"].items()}}
    (MEDIA / "manifest.json").write_text(json.dumps(manifest, indent=1))
    print("done ->", MEDIA)


if __name__ == "__main__":
    main()
