"""TikTok connect (BE-08, US-06), for now a labelled DEMO stand-in. The endpoints are in glow/tiktok_api.py.

The real connect needs a TikTok developer app and GLOW on its HTTPS domain (docs/tiktok-app-setup.md). Neither exists
yet, so the real flow (OAuth, encrypted tokens, the Display API stats provider) is not built. Until it is:

- configured(): the real connect's secrets (TIKTOK_CLIENT_KEY, TIKTOK_CLIENT_SECRET, GLOW_SECRET) are all set. Even
  then nothing connects: the real flow is still to build, so "Conectează TikTok" answers 503 tiktok_not_configured.
- demo_enabled(): GLOW_TIKTOK_DEMO=1 on a server without those secrets. "Conectează TikTok" then connects the fan to
  a dummy account read from data/demo/tiktok_demo.json, whose name says it is a demo. The connections live in this
  process's memory, so a restart forgets them. A missing or broken file logs a warning and turns demo mode off.

A demo connection proves nothing, so it changes nothing GLOW trusts (CLAUDE.md §4.5): no post becomes verified, no
snapshot says "tiktok", the stats stay simulated and labelled, and perks count exactly as before. glow/stats.py does
not read it (its connected_owners() still answers nobody). It only changes what the fan is shown, through two flags
computed at answer time and never stored (demo_connected): a linked post's `demo_verified` ("verificat · DEMO") and
its stats' `demo_tiktok` ("TikTok · DEMO", the same simulated numbers). Both disappear on disconnect or a restart.

GET /api/me shows me_block(): {"available", "connected", "display_name", "status", "demo"}.
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEMO_ACCOUNT_FILE = ROOT / "data" / "demo" / "tiktok_demo.json"
SECRETS = ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET", "GLOW_SECRET")
MAX_NAME_CHARS = 64

logger = logging.getLogger("uvicorn.error").getChild("glow.tiktok")   # shown in the API's output

_demo_connections: dict[str, str] = {}   # user id -> the demo account's display name, in memory only
_lock = threading.Lock()                 # endpoints run in FastAPI's thread pool
_warned: set[str] = set()                # each problem with the demo file is logged once, not on every /api/me


def configured() -> bool:
    """True only when the real connect's three secrets are all set (never logged, never shown)."""
    return all(os.environ.get(name, "").strip() for name in SECRETS)


def demo_account(path: Path | None = None) -> dict | None:
    """The dummy account of demo mode, {"display_name": ...}, or None when the file is missing or broken (logged once).
    Its name must say "demo", so it can never pass for a real person or a real TikTok account."""
    path = DEMO_ACCOUNT_FILE if path is None else path
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        name = data.get("display_name") if isinstance(data, dict) else None
        if not isinstance(name, str) or not name.strip():
            raise ValueError("it has no display_name")
        name = name.strip()
        if len(name) > MAX_NAME_CHARS:
            raise ValueError(f"its display_name is longer than {MAX_NAME_CHARS} characters")
        if "demo" not in name.lower():
            raise ValueError("its display_name does not say demo")
    except (OSError, ValueError) as error:   # json.JSONDecodeError and UnicodeDecodeError are ValueErrors
        problem = f"TikTok demo mode is off: cannot use {path.name} ({type(error).__name__}: {error})"
        if problem not in _warned:
            _warned.add(problem)
            logger.warning(problem)
        return None
    return {"display_name": name}


def demo_enabled() -> bool:
    """Demo mode: GLOW_TIKTOK_DEMO=1, the real connect not configured, and a usable demo account file."""
    if os.environ.get("GLOW_TIKTOK_DEMO", "").strip() != "1" or configured():
        return False
    return demo_account() is not None


def connect_demo(user_id: str) -> bool:
    """Connect this user to the demo account. False, and nothing stored, when demo mode is off."""
    account = demo_account() if demo_enabled() else None
    if account is None:
        return False
    with _lock:
        _demo_connections[user_id] = account["display_name"]
    logger.info("tiktok demo: %s connected to the demo account (nothing verified, stats stay simulated)", user_id)
    return True


def disconnect(user_id: str) -> None:
    """Forget this user's connection. Fine when there is none (DELETE /api/tiktok is idempotent)."""
    with _lock:
        was = _demo_connections.pop(user_id, None)
    if was is not None:
        logger.info("tiktok demo: %s disconnected", user_id)


def forget_all() -> None:
    """Forget every demo connection, as a restart does (tests use it)."""
    with _lock:
        _demo_connections.clear()


def demo_connected(user_id: str) -> bool:
    """The fan is connected to the demo account (and demo mode is on): what is shown as DEMO TikTok data."""
    if not demo_enabled():
        return False
    with _lock:
        return user_id in _demo_connections


def me_block(user_id: str) -> dict:
    """GET /api/me's "tiktok": BE-08's block plus "demo".

    available: the fan can tap "Conectează TikTok" (only in demo mode until the real connect is built);
    connected, display_name, status: the fan's connection ("ok"), or false / null / null;
    demo: everything here is a dummy, so the app labels it."""
    demo = demo_enabled()
    with _lock:
        name = _demo_connections.get(user_id) if demo else None
    return {"available": demo, "connected": name is not None, "display_name": name,
            "status": "ok" if name is not None else None, "demo": demo}
