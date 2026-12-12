"""Screenshot the running prototype for quick visual checks (final checks happen in real Chrome).
usage: [GLOW_PORT=5174] shoot.py OUTDIR route[@t1,t2,...] ... [--w=1440 --h=691]   e.g. login@3 clips@4 studio/fan_01@2,6,12,20,27
"""
import asyncio, sys
from playwright.async_api import async_playwright
ARGS = ["--use-gl=angle", "--use-angle=vulkan", "--enable-gpu", "--ignore-gpu-blocklist", "--autoplay-policy=no-user-gesture-required"]
import os
BASE = f"http://127.0.0.1:{os.environ.get('GLOW_PORT', '5173')}/"
async def main(out, items, w=1440, h=900):
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True, args=ARGS)
        for it in items:
            route, _, ts = it.partition("@")
            times = [float(x) for x in ts.split(",")] if ts else [3]
            ctx = await b.new_context(viewport={"width": w, "height": h}, device_scale_factor=1)
            pg = await ctx.new_page()
            logs = []
            pg.on("console", lambda m: logs.append(f"{m.type}: {m.text}") if m.type in ("error", "warning") else None)
            pg.on("pageerror", lambda e: logs.append(f"pageerror: {e}"))
            if route != "login":
                await pg.add_init_script("sessionStorage.setItem('glow.signedIn','1')")
            await pg.goto(BASE + "#/" + route)
            last = 0
            for t in times:
                await pg.wait_for_timeout(int((t - last) * 1000)); last = t
                name = route.replace("/", "_") + f"_{t:g}.png"
                await pg.screenshot(path=f"{out}/{name}")
            for l in logs[:8]: print(route, l)
            await ctx.close()
        await b.close()
if __name__ == "__main__":
    a = [x for x in sys.argv[2:] if not x.startswith("--")]
    w = next((int(x.split("=")[1]) for x in sys.argv if x.startswith("--w=")), 1440)
    h = next((int(x.split("=")[1]) for x in sys.argv if x.startswith("--h=")), 900)
    asyncio.run(main(sys.argv[1], a, w, h))
