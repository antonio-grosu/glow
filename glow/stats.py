"""Post stats (BE-07, US-05): snapshots and the providers that fetch them. No database, no HTTP route, no job here.

A provider answers one question for a batch of linked TikTok posts: how many views, likes, comments and shares does
each have now? Its interface is `fetch(posts) -> {post_id: Snapshot | Gone | FetchError}`. Two providers fit it:

- SimulatedProvider (here): a deterministic growth curve, for the demo and until TikTok connect exists (assumption
  A10). Every snapshot it makes says `source: "simulated"`, so the app labels it "simulat" (CLAUDE.md §4.5).
- TikTokProvider (BE-08, not built yet): TikTok's Display API, with real numbers, for posts verified on the owner's
  connected account. Until then TikTokNotAvailable stands in for it.

choose_source() picks the provider of each post. The snapshots table, the refresh job and the endpoints come in the
second part of BE-07: they need BE-06's clip_posts table.

    GLOW_STATS_SIMULATED   1: posts that TikTok does not serve get simulated stats (default: off, so no stats)

Try the curve: python -m glow.stats <tiktok video id>
"""
from __future__ import annotations

import hashlib
import math
import os
import sys
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Literal, Protocol, runtime_checkable

from glow.auth import utc_now

Source = Literal["tiktok", "simulated"]
SOURCES: tuple[str, ...] = ("tiktok", "simulated")
PostId = int | str               # clip_posts.id (BE-06)

MANUAL_REFRESH_EVERY_S = 60      # US-05 AC4: "Reîmprospătează" at most once a minute per post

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


def provider_for(source: Source | None) -> StatsProvider | None:
    """The provider behind choose_source()'s answer. For "tiktok" that is TikTokNotAvailable until BE-08 is built."""
    if source == "tiktok":
        return TikTokNotAvailable()
    if source == "simulated":
        return SimulatedProvider()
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
