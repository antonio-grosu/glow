"""Render a few still frames per camera for a quick visual check. Usage: stills.py OUTDIR cam:t [cam:t ...]"""
import asyncio, base64, sys
from playwright.async_api import async_playwright
BASE = "http://127.0.0.1:5173/footage.html"
ARGS = ["--use-gl=angle", "--use-angle=vulkan", "--enable-gpu", "--ignore-gpu-blocklist"]
async def main(out, items):
    async with async_playwright() as p:
        b = await p.chromium.launch(headless=True, args=ARGS)
        for it in items:
            cam, t = it.split(":")
            pg = await b.new_page()
            await pg.goto(f"{BASE}?cam={cam}")
            await pg.wait_for_function("window.__ready === true", timeout=30000)
            data = await pg.evaluate(f"window.__renderFrame({float(t)})")
            open(f"{out}/{cam}_{t}.jpg", "wb").write(base64.b64decode(data.split(",")[1]))
            await pg.close()
        await b.close()
asyncio.run(main(sys.argv[1], sys.argv[2:]))
