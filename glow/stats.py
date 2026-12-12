"""Post stats (BE-07, US-05): the providers that fetch a linked post's numbers, the snapshots table and the refresh job.

A provider answers one question for a batch of linked TikTok posts: how many views, likes, comments and shares does
each have now? Its interface is `fetch(posts) -> {post_id: Snapshot | Gone | FetchError}`. Two providers fit it:

- SimulatedProvider (here): a deterministic growth curve, for the demo and until TikTok connect exists (assumption
  A10). Every snapshot it makes says `source: "simulated"`, so the app labels it "simulat" (CLAUDE.md §4.5).
- TikTokProvider (BE-08, not built yet): TikTok's Display API, with real numbers, for posts verified on the owner's
  connected account. Until then TikTokNotAvailable stands in for it.

choose_source() picks the provider of each post. What they answer is saved in `post_stats` (004_post_stats.sql), one
row per post and fetch, never deleted (Q12):

- at link time, the first snapshot (refresh_post, called by BE-06's link endpoint, US-05 AC5);
- by the refresh job (refresh_loop, started with the API): active posts linked in the last 30 days, every 15 minutes,
  in batches of 20, in a thread of its own, never on the editing worker;
- when the fan taps "Reîmprospătează" (claim_manual_refresh), at most once a minute per post.

The endpoints are in glow/stats_api.py.

    GLOW_STATS_SIMULATED   1: posts that TikTok does not serve get simulated stats (default: off, so no stats)
    GLOW_STATS_REFRESH_S   seconds between two refreshes of a post (default 900); e.g. 30 to watch the job work

Try the curve: python -m glow.stats <tiktok video id>
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import math
import os
import sys
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol, runtime_checkable

from glow import db, perks, tiktok
from glow.auth import env_limit, iso, parse_iso, utc_now

Source = Literal["tiktok", "simulated"]
SOURCES: tuple[str, ...] = ("tiktok", "simulated")
PostId = int | str               # clip_posts.id (BE-06)

MANUAL_REFRESH_EVERY_S = 60      # US-05 AC4: "Reîmprospătează" at most once a minute per post
REFRESH_EVERY_S = 15 * 60        # the job refreshes a post every 15 minutes (GLOW_STATS_REFRESH_S changes it)
REFRESH_FOR_DAYS = 30            # ... while it was linked less than 30 days ago
BATCH_SIZE = 20                  # posts per provider call: TikTok's video query takes at most 20 ids
HISTORY_LIMIT = 200              # snapshots in a stats answer, the latest ones
JOB_LOOKS_EVERY_S = 60           # how often the job looks for posts due (less when the interval is shortened)

logger = logging.getLogger("uvicorn.error").getChild("glow.stats")   # shown in the API's output, like glow/posts_api.py

# The simulated curve, per video. Invented but plausible for a TikTok festival clip; never shown without "simulat".
FINAL_VIEWS = (2_000, 200_000)   # where the views level off (log-uniform: most clips small, a few big)
VIEWS_AT_LINK = (0.02, 0.10)     # share of those views the post already had when the fan linked it
SETTLE_HOURS = (12.0, 72.0)      # time constant: about 63% of the remaining views come within it
LIKE_RATE = (0.04, 0.12)         # likes per view
COMMENT_RATE = (0.002, 0.010)    # comments per view
SHARE_RATE = (0.004, 0.030)      # shares per view


# --- what a provider gets and gives ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class PostRef:
    """What a provider needs to know about a linked post. The second part of BE-07 builds it from a clip_posts row."""
    id: PostId
    video_id: str                # TikTok's id of the video, from the canonical link (BE-06)
    linked_at: datetime          # when the fan linked it, timezone-aware (UTC)
    user_id: str | None = None   # the post's owner: TikTok answers per account, so BE-08 groups posts by owner

    def __post_init__(self) -> None:
        if self.linked_at.tzinfo is None:
            raise ValueError("linked_at must be timezone-aware (UTC)")


@dataclass(frozen=True)
class Snapshot:
    """A post's numbers at one moment, and where they come from. Completion rate is never part of it (CLAUDE.md §3)."""
    fetched_at: datetime
    views: int
    likes: int
    comments: int
    shares: int
    source: Source

    def __post_init__(self) -> None:
        if self.fetched_at.tzinfo is None:
            raise ValueError("fetched_at must be timezone-aware (UTC)")
        for name in ("views", "likes", "comments", "shares"):
            value = getattr(self, name)
            if type(value) is not int or value < 0:
                raise ValueError(f"{name} must be a whole number of at least 0, not {value!r}")
        if self.source not in SOURCES:
            raise ValueError(f"source must be one of {SOURCES}, not {self.source!r}")


@dataclass(frozen=True)
class Gone:
    """The video was removed or made private: the post shows "Postarea nu mai există" and refreshing stops (US-05)."""
    detail: str = "the video was removed or made private"


@dataclass(frozen=True)
class FetchError:
    """The provider could not answer for this post this time. Returned, not raised: the post keeps its last numbers
    with "nu s-au putut actualiza · <time>" (US-05 AC7), and the next refresh tries again."""
    code: str                    # snake_case, e.g. "tiktok_not_available"
    detail: str                  # plain language, for clip_posts.last_error and the logs


Result = Snapshot | Gone | FetchError


@runtime_checkable
class StatsProvider(Protocol):
    """Fetches the numbers of a batch of posts. Every post asked about gets exactly one answer, keyed by its id."""
    source: Source

    def fetch(self, posts: Sequence[PostRef]) -> dict[PostId, Result]: ...


# --- the simulated provider ------------------------------------------------------------------------------------------

def _unit(video_id: str, name: str) -> float:
    """A number in [0, 1) that depends only on the video and the name: the same on every machine and in every run
    (hashlib, not hash(), which Python salts per process)."""
    digest = hashlib.sha256(f"{video_id}|{name}".encode()).digest()
    return int.from_bytes(digest[:8], "big") / 2**64


def _pick(video_id: str, name: str, bounds: tuple[float, float], log: bool = False) -> float:
    """This video's value for one parameter, between the bounds (spread evenly, or evenly in log scale)."""
    low, high = bounds
    u = _unit(video_id, name)
    return low * (high / low) ** u if log else low + (high - low) * u


def simulated_counts(video_id: str, seconds_since_link: float) -> tuple[int, int, int, int]:
    """(views, likes, comments, shares) of a simulated post, `seconds_since_link` after it was linked.

    Views rise from what the post had when linked towards the level where they settle, fast at first and slower and
    slower (1 - e^(-t/τ)). Likes, comments and shares are fixed fractions of the views. The video id picks every
    parameter, so the same video at the same time always gives the same numbers, and no count ever goes down."""
    final = _pick(video_id, "final_views", FINAL_VIEWS, log=True)
    at_link = _pick(video_id, "views_at_link", VIEWS_AT_LINK)
    tau_s = _pick(video_id, "settle_hours", SETTLE_HOURS) * 3600
    grown = -math.expm1(-max(seconds_since_link, 0.0) / tau_s)   # 1 - e^(-t/τ): 0 at linking, towards 1
    views = math.floor(final * (at_link + (1 - at_link) * grown))
    likes = math.floor(views * _pick(video_id, "like_rate", LIKE_RATE))
    comments = math.floor(views * _pick(video_id, "comment_rate", COMMENT_RATE))
    shares = math.floor(views * _pick(video_id, "share_rate", SHARE_RATE))
    return views, likes, comments, shares


def simulated_snapshot(post: PostRef, now: datetime) -> Snapshot:
    """The simulated snapshot of a post at `now`. A post linked "in the future" (clocks apart) counts as just linked."""
    views, likes, comments, shares = simulated_counts(post.video_id, (now - post.linked_at).total_seconds())
    return Snapshot(fetched_at=now, views=views, likes=likes, comments=comments, shares=shares, source="simulated")


class SimulatedProvider:
    """Stats without TikTok, labelled "simulated" (A10). Never Gone and never an error: a simulated video stays up."""
    source: Source = "simulated"

    def __init__(self, clock: Callable[[], datetime] = utc_now):
        self.clock = clock

    def fetch(self, posts: Sequence[PostRef]) -> dict[PostId, Result]:
        now = self.clock()
        return {post.id: simulated_snapshot(post, now) for post in posts}


# --- TikTok's place, until BE-08 -------------------------------------------------------------------------------------

TIKTOK_NOT_AVAILABLE = FetchError(
    code="tiktok_not_available",
    detail="TikTok stats are not available yet: they come with TikTok connect (BE-08)",
)


class TikTokNotAvailable:
    """Stands in for BE-08's TikTokProvider. Every post gets TIKTOK_NOT_AVAILABLE and keeps its last numbers. Nothing
    is simulated in its place: the post's numbers are labelled "TikTok", so they must be real."""
    source: Source = "tiktok"

    def fetch(self, posts: Sequence[PostRef]) -> dict[PostId, Result]:
        return {post.id: TIKTOK_NOT_AVAILABLE for post in posts}


# --- which provider, and when a fan may refresh ----------------------------------------------------------------------

def simulated_enabled(env: Mapping[str, str] | None = None) -> bool:
    """True when GLOW_STATS_SIMULATED is 1, the only value that turns the simulated provider on."""
    env = os.environ if env is None else env
    return env.get("GLOW_STATS_SIMULATED", "").strip() == "1"


def choose_source(*, owner_connected: bool, verified: bool, simulated_on: bool) -> Source | None:
    """Which provider serves a post's stats (BE-07): TikTok when the owner has connected TikTok and the post is verified
    on that account (BE-08); otherwise the simulated provider when it is on; otherwise none, and the post has no stats."""
    if owner_connected and verified:
        return "tiktok"
    if simulated_on:
        return "simulated"
    return None


def provider_for(source: Source | None, clock: Callable[[], datetime] = utc_now) -> StatsProvider | None:
    """The provider behind choose_source()'s answer. For "tiktok" that is TikTokNotAvailable until BE-08 is built."""
    if source == "tiktok":
        return TikTokNotAvailable()
    if source == "simulated":
        return SimulatedProvider(clock)
    return None


def retry_after_s(last_refresh_at: datetime | None, now: datetime) -> int:
    """0 when the fan may refresh this post now; otherwise the whole seconds left, for `429 refresh_too_soon`
    (+ `retry_after_s`) and "Poți reîmprospăta peste N s" (US-05 AC4: at most once a minute per post). Counted from
    the post's last refresh, whoever made it (the first snapshot, the job or the fan): clip_posts.last_refresh_at."""
    if last_refresh_at is None:
        return 0
    elapsed = max((now - last_refresh_at).total_seconds(), 0.0)
    if elapsed >= MANUAL_REFRESH_EVERY_S:
        return 0
    return math.ceil(MANUAL_REFRESH_EVERY_S - elapsed)


# --- the database: snapshots, refreshes, what the endpoints answer ----------------------------------------------------

POST_COLUMNS = "id, clip_id, user_id, video_id, verified, status, linked_at, last_refresh_at, last_error"


def refresh_every_s() -> int:
    """Seconds between two refreshes of a post: 900, or GLOW_STATS_REFRESH_S (a whole number of at least 1)."""
    return env_limit("GLOW_STATS_REFRESH_S", REFRESH_EVERY_S)


def connected_owners(user_ids: Iterable[str]) -> set[str]:
    """Which of these users have connected their TikTok. Nobody yet: TikTok connect is BE-08."""
    return set()


def source_of(post: dict, connected: set[str] | None = None) -> Source | None:
    """Which provider serves this clip_posts row now (choose_source on the row)."""
    connected = connected_owners([post["user_id"]]) if connected is None else connected
    return choose_source(owner_connected=post["user_id"] in connected, verified=bool(post["verified"]),
                         simulated_on=simulated_enabled())


def post_ref(post: dict) -> PostRef:
    """The PostRef of a clip_posts row."""
    return PostRef(id=post["id"], video_id=post["video_id"], linked_at=parse_iso(post["linked_at"]),
                   user_id=post["user_id"])


def batches(items: Sequence, size: int = BATCH_SIZE) -> list[list]:
    """The items in groups of `size`, in order; the last group may be smaller."""
    return [list(items[i:i + size]) for i in range(0, len(items), size)]


def fetch_all(posts: Sequence[dict], now: datetime, provider_for=provider_for) -> dict[PostId, Result]:
    """Ask each post's provider for its numbers at `now`, in batches of 20. Posts without a provider are left out. A
    provider that crashes fails only its own batch, as a FetchError per post."""
    connected = connected_owners({post["user_id"] for post in posts})
    by_source: dict[Source, list[PostRef]] = {}
    for post in posts:
        source = source_of(post, connected)
        if source is not None:
            by_source.setdefault(source, []).append(post_ref(post))
    results: dict[PostId, Result] = {}
    for source, refs in by_source.items():
        provider = provider_for(source, clock=lambda: now)
        for batch in batches(refs):
            try:
                results.update(provider.fetch(batch))
            except Exception:
                logger.exception("the %s stats provider failed on %d post(s)", source, len(batch))
                failed = FetchError("stats_provider_failed", f"the {source} stats provider failed")
                results.update({ref.id: failed for ref in batch})
    return results


def save(results: Mapping[PostId, Result], now: datetime) -> None:
    """Write what the providers answered, in one transaction: a snapshot row, a post marked gone (its refreshing
    stops), or the error next to the last known numbers. Every post answered gets last_refresh_at = now."""
    with db.transaction() as conn:
        for post_id, result in results.items():
            if isinstance(result, Snapshot):
                conn.execute("INSERT OR IGNORE INTO post_stats (post_id, fetched_at, views, likes, comments, shares, "
                             "source) VALUES (?, ?, ?, ?, ?, ?, ?)",
                             (post_id, iso(result.fetched_at), result.views, result.likes, result.comments,
                              result.shares, result.source))
                conn.execute("UPDATE clip_posts SET last_refresh_at = ?, last_error = NULL WHERE id = ?",
                             (iso(now), post_id))
            elif isinstance(result, Gone):
                conn.execute("UPDATE clip_posts SET status = 'gone', last_refresh_at = ?, last_error = NULL "
                             "WHERE id = ?", (iso(now), post_id))
            else:
                conn.execute("UPDATE clip_posts SET last_refresh_at = ?, last_error = ? WHERE id = ?",
                             (iso(now), result.detail, post_id))
    perks.after_refresh([post_id for post_id, result in results.items() if isinstance(result, Snapshot)])  # BE-09


def get_post(clip_id: str | None, post_id: str, user_id: str) -> dict | None:
    """The clip_posts row if it belongs to this user and, when clip_id is given, is that clip's post; else None (also
    when it does not exist). clip_id None: any of the user's posts, with or without GLOW (BE-16)."""
    return db.connect().execute(f"SELECT {POST_COLUMNS} FROM clip_posts WHERE id = ? AND user_id = ? "
                                "AND (? IS NULL OR clip_id = ?)", (post_id, user_id, clip_id, clip_id)).fetchone()


def refresh_post(post_id: str, now: datetime | None = None, provider_for=provider_for) -> Result | None:
    """Fetch one post's numbers now and save them: the first snapshot right after a link (US-05 AC5). Never raises, so a
    link never fails because of stats: a failure is logged. None when the post has no provider (or does not exist)."""
    now = now or utc_now()
    try:
        post = db.connect().execute(f"SELECT {POST_COLUMNS} FROM clip_posts WHERE id = ?", (post_id,)).fetchone()
        if post is None or post["status"] != "active":
            return None
        results = fetch_all([post], now, provider_for)
        save(results, now)
        return results.get(post_id)
    except Exception:
        logger.exception("first stats snapshot of post %s failed", post_id)
        return None


def claim_manual_refresh(post_id: str, now: datetime) -> int:
    """For "Reîmprospătează": 0 when the fan may refresh this post now, and the refresh is claimed (last_refresh_at =
    now, under the write lock, so two taps at once make one refresh); otherwise the seconds left (429)."""
    with db.transaction() as conn:
        row = conn.execute("SELECT last_refresh_at FROM clip_posts WHERE id = ?", (post_id,)).fetchone()
        last = parse_iso(row["last_refresh_at"]) if row and row["last_refresh_at"] else None
        wait = retry_after_s(last, now)
        if wait == 0:
            conn.execute("UPDATE clip_posts SET last_refresh_at = ? WHERE id = ?", (iso(now), post_id))
        return wait


def due_posts(now: datetime, every_s: int | None = None) -> list[dict]:
    """The posts the job refreshes now: active, linked in the last 30 days, and not refreshed for `every_s` seconds
    (15 minutes) or never. Oldest link first."""
    every_s = refresh_every_s() if every_s is None else every_s
    since = iso(now - timedelta(days=REFRESH_FOR_DAYS))
    stale = iso(now - timedelta(seconds=every_s))
    return db.connect().execute(
        f"SELECT {POST_COLUMNS} FROM clip_posts WHERE status = 'active' AND linked_at > ? "
        "AND (last_refresh_at IS NULL OR last_refresh_at <= ?) ORDER BY linked_at, id", (since, stale)).fetchall()


def run_once(now: datetime | None = None, provider_for=provider_for) -> int:
    """One pass of the refresh job: fetch and save every post due. How many posts got an answer."""
    now = now or utc_now()
    results = fetch_all(due_posts(now), now, provider_for)
    if results:
        save(results, now)
    return len(results)


def next_refresh_at(post: dict, now: datetime, every_s: int | None = None) -> str | None:
    """When the job refreshes this post next, or None when it will not: the post is gone, has no provider, or its 30
    days are over."""
    if post["status"] != "active" or source_of(post) is None:
        return None
    every_s = refresh_every_s() if every_s is None else every_s
    due = parse_iso(post["last_refresh_at"]) + timedelta(seconds=every_s) if post["last_refresh_at"] else now
    if due >= parse_iso(post["linked_at"]) + timedelta(days=REFRESH_FOR_DAYS):
        return None
    return iso(max(due, now))


def stats_body(post: dict, now: datetime) -> dict:
    """What GET …/stats and POST …/refresh answer: the source, the latest numbers, the history (the latest 200, oldest
    first), the last error and the next refresh. Every snapshot carries its source, so every simulated number is
    labelled; `source` is the latest snapshot's (else the provider's that will make the first one). `demo_tiktok`: the fan
    has BE-08's demo connection, so the app shows these simulated numbers as "TikTok · DEMO"; `source` stays the truth."""
    rows = db.connect().execute(
        "SELECT fetched_at, views, likes, comments, shares, source FROM post_stats WHERE post_id = ? "
        "ORDER BY fetched_at DESC LIMIT ?", (post["id"], HISTORY_LIMIT)).fetchall()
    history = rows[::-1]
    latest = history[-1] if history else None
    return {
        "source": latest["source"] if latest else source_of(post),
        "latest": latest,
        "history": history,
        "last_error": post["last_error"],
        "next_refresh_at": next_refresh_at(post, now),
        "demo_tiktok": tiktok.demo_connected(post["user_id"]),
    }


def totals(user_id: str) -> dict:
    """GET /api/me/stats: the user's posts of GLOW clips and the sum of each one's latest numbers. Posts made without
    GLOW (BE-16) are for analysis only and stay out. `simulated` is true when any of those numbers is simulated
    (CLAUDE.md §4.5). A post without a snapshot yet counts with 0."""
    rows = db.connect().execute(
        "SELECT s.views, s.likes, s.comments, s.shares, s.source FROM clip_posts p "
        "LEFT JOIN post_stats s ON s.post_id = p.id "
        "AND s.fetched_at = (SELECT MAX(fetched_at) FROM post_stats WHERE post_id = p.id) "
        "WHERE p.user_id = ? AND p.origin = 'glow'", (user_id,)).fetchall()
    total = {"posts": len(rows)}
    for key in ("views", "likes", "comments", "shares"):
        total[key] = sum(row[key] or 0 for row in rows)
    total["simulated"] = any(row["source"] == "simulated" for row in rows)
    return total


# --- the refresh job --------------------------------------------------------------------------------------------------

def looks_every_s(every_s: int) -> float:
    """How often the job looks for posts due: every minute, or 4 times per interval when it is shorter than 4 minutes,
    so a post is refreshed at most a minute (or a quarter interval) late."""
    return min(float(JOB_LOOKS_EVERY_S), max(1.0, every_s / 4))


def has_tables() -> bool:
    """Whether 003_posts.sql and 004_post_stats.sql are applied (a test may start the API with other migrations)."""
    found = db.connect().execute("SELECT COUNT(*) AS n FROM sqlite_master WHERE type = 'table' "
                                 "AND name IN ('clip_posts', 'post_stats')").fetchone()
    return found["n"] == 2


def job_pass() -> int:
    """One pass of the job in its own thread: run_once, or nothing without the tables."""
    return run_once() if has_tables() else 0


async def refresh_loop() -> None:
    """The refresh job, started with the API (glow/api.py) and cancelled when it stops. Its first pass is a minute after
    the start, then it keeps looking for posts due. Each pass runs in asyncio's thread pool, never on the editing worker,
    so it never delays an edit; one failed pass is logged and the next one tries again."""
    while True:
        await asyncio.sleep(looks_every_s(refresh_every_s()))
        try:
            refreshed = await asyncio.to_thread(job_pass)
        except Exception:
            logger.exception("stats refresh pass failed")
            continue
        if refreshed:
            logger.info("stats: refreshed %d post(s)", refreshed)


# --- CLI: what the demo's numbers look like --------------------------------------------------------------------------

CURVE_POINTS = (("at linking", 0), ("1 min", 60), ("15 min", 900), ("1 h", 3600), ("6 h", 6 * 3600),
                ("1 day", 86400), ("3 days", 3 * 86400), ("7 days", 7 * 86400), ("30 days", 30 * 86400))


def main(argv: Sequence[str] | None = None) -> None:
    """python -m glow.stats <video id>: the simulated numbers of that video over its first 30 days."""
    args = list(sys.argv[1:] if argv is None else argv)
    if len(args) != 1:
        sys.exit("usage: python -m glow.stats <tiktok video id>")
    linked = utc_now()
    post = PostRef(id=1, video_id=args[0], linked_at=linked)
    print(f"video {args[0]}, simulated (GLOW_STATS_SIMULATED=1 turns it on in the app)")
    print(f"{'':>11} {'views':>9} {'likes':>8} {'comments':>9} {'shares':>7}")
    for label, seconds in CURVE_POINTS:
        snap = simulated_snapshot(post, linked + timedelta(seconds=seconds))
        print(f"{label:>11} {snap.views:>9,} {snap.likes:>8,} {snap.comments:>9,} {snap.shares:>7,}")


if __name__ == "__main__":
    main()
