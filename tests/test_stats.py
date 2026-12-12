"""Post stats providers of glow/stats.py (BE-07, US-05): the simulated growth curve (deterministic, never decreasing,
plausible fractions, labelled "simulated"), the GLOW_STATS_SIMULATED switch, the provider of each post and the manual
refresh limit. Pure unit tests: no database, no HTTP."""
from datetime import datetime, timedelta, timezone

import pytest

from glow import stats

LINKED = datetime(2026, 12, 12, 21, 0, tzinfo=timezone.utc)
VIDEO = "7312345678901234567"
VIDEOS = [str(7300000000000000000 + i * 7919) for i in range(200)]

# The first 10 minutes second by second, the first day minute by minute, then hour by hour up to 60 days.
SWEEP_S = [*range(0, 600), *range(600, 86400, 60), *range(86400, 60 * 86400, 3600)]


def post(video_id: str = VIDEO, post_id: int = 1, linked_at: datetime = LINKED) -> stats.PostRef:
    return stats.PostRef(id=post_id, video_id=video_id, linked_at=linked_at)


def at(seconds: float) -> datetime:
    return LINKED + timedelta(seconds=seconds)


# --- deterministic -------------------------------------------------------------------------------------------------

def test_the_same_video_at_the_same_time_gives_the_same_numbers():
    first = stats.SimulatedProvider(clock=lambda: at(3600)).fetch([post()])
    again = stats.SimulatedProvider(clock=lambda: at(3600)).fetch([post(post_id=1)])
    assert first == again


def test_the_numbers_are_pinned_on_every_machine():
    # sha256 + expm1 + floor: no per-process salt, so these never change. If you change the curve on purpose,
    # update them: the demo's numbers change with it.
    assert stats.simulated_counts(VIDEO, 0) == (4303, 341, 41, 112)
    assert stats.simulated_counts(VIDEO, 86400) == (33697, 2675, 324, 881)


def test_only_the_video_and_the_time_since_linking_count():
    linked_later = LINKED + timedelta(days=3)
    a = stats.simulated_snapshot(post(post_id=1), at(7200))
    b = stats.simulated_snapshot(post(post_id=99, linked_at=linked_later), linked_later + timedelta(seconds=7200))
    assert (a.views, a.likes, a.comments, a.shares) == (b.views, b.likes, b.comments, b.shares)


def test_different_videos_grow_differently():
    finals = {stats.simulated_counts(v, 30 * 86400)[0] for v in VIDEOS}
    assert len(finals) > 190
    assert min(finals) >= stats.FINAL_VIEWS[0] * 0.9 and max(finals) <= stats.FINAL_VIEWS[1]


# --- never decreasing, and growing in the demo ----------------------------------------------------------------------

def test_no_count_ever_goes_down():
    for video in VIDEOS[:50]:
        previous = stats.simulated_counts(video, SWEEP_S[0])
        for seconds in SWEEP_S[1:]:
            counts = stats.simulated_counts(video, seconds)
            assert all(now >= before for now, before in zip(counts, previous)), (video, seconds, previous, counts)
            previous = counts


def test_views_grow_between_two_runs_of_the_refresh_job():
    for video in VIDEOS:
        assert stats.simulated_counts(video, 900)[0] > stats.simulated_counts(video, 0)[0]          # every 15 min
        assert stats.simulated_counts(video, 86400)[0] > 2 * stats.simulated_counts(video, 0)[0]    # a day later


def test_a_post_already_has_views_when_linked_and_levels_off():
    for video in VIDEOS:
        at_link, settled = stats.simulated_counts(video, 0)[0], stats.simulated_counts(video, 60 * 86400)[0]
        assert at_link > 0
        assert stats.VIEWS_AT_LINK[0] - 1 / settled <= at_link / settled <= stats.VIEWS_AT_LINK[1] * 1.01


def test_a_post_linked_in_the_future_counts_as_just_linked():
    assert stats.simulated_snapshot(post(), at(-120)).views == stats.simulated_counts(VIDEO, 0)[0]


# --- plausible fractions of the views -------------------------------------------------------------------------------

@pytest.mark.parametrize("seconds", [0, 900, 86400, 30 * 86400])
def test_likes_comments_and_shares_are_plausible_fractions_of_views(seconds):
    for video in VIDEOS:
        views, likes, comments, shares = stats.simulated_counts(video, seconds)
        slack = 1 / views                                     # floor() may take away up to one
        assert stats.LIKE_RATE[0] - slack <= likes / views <= stats.LIKE_RATE[1]
        assert stats.COMMENT_RATE[0] - slack <= comments / views <= stats.COMMENT_RATE[1]
        assert stats.SHARE_RATE[0] - slack <= shares / views <= stats.SHARE_RATE[1]
        assert comments < likes < views and shares < views


# --- labelled "simulated", one answer per post ----------------------------------------------------------------------

def test_every_simulated_value_is_labelled_simulated():
    posts = [post(video, post_id=i) for i, video in enumerate(VIDEOS)]
    for seconds in (0, 60, 900, 86400):
        results = stats.SimulatedProvider(clock=lambda: at(seconds)).fetch(posts)
        assert all(isinstance(r, stats.Snapshot) and r.source == "simulated" for r in results.values())


def test_fetch_answers_every_post_by_its_id_at_the_clocks_time():
    posts = [post("111", post_id=7), post("222", post_id="p_8"), post("333", post_id=9)]
    results = stats.SimulatedProvider(clock=lambda: at(900)).fetch(posts)
    assert list(results) == [7, "p_8", 9]
    assert all(r.fetched_at == at(900) for r in results.values())
    assert stats.SimulatedProvider().fetch([]) == {}


def test_the_default_clock_is_utc_to_the_second():
    snap = stats.SimulatedProvider().fetch([post()])[1]
    assert snap.fetched_at.tzinfo == timezone.utc and snap.fetched_at.microsecond == 0


def test_both_providers_fit_the_interface():
    assert isinstance(stats.SimulatedProvider(), stats.StatsProvider)
    assert isinstance(stats.TikTokNotAvailable(), stats.StatsProvider)


# --- the GLOW_STATS_SIMULATED switch --------------------------------------------------------------------------------

@pytest.mark.parametrize("value, on", [
    (None, False), ("", False), ("0", False), ("true", False), ("yes", False), ("on", False), ("2", False),
    ("1", True), (" 1 ", True), ("1\n", True),
])
def test_simulated_stats_are_on_only_with_glow_stats_simulated_1(monkeypatch, value, on):
    if value is None:
        monkeypatch.delenv("GLOW_STATS_SIMULATED", raising=False)
    else:
        monkeypatch.setenv("GLOW_STATS_SIMULATED", value)
    assert stats.simulated_enabled() is on


def test_the_switch_can_read_a_given_environment():
    assert stats.simulated_enabled({"GLOW_STATS_SIMULATED": "1"}) is True
    assert stats.simulated_enabled({}) is False


# --- which provider serves a post -----------------------------------------------------------------------------------

@pytest.mark.parametrize("owner_connected, verified, simulated_on, source", [
    (True, True, True, "tiktok"),          # real numbers win over simulated ones
    (True, True, False, "tiktok"),
    (True, False, True, "simulated"),      # connected, but the post is not on that account
    (True, False, False, None),
    (False, True, True, "simulated"),      # disconnected: the post is no longer served by TikTok (US-06 AC6)
    (False, True, False, None),
    (False, False, True, "simulated"),     # the demo, before TikTok connect exists
    (False, False, False, None),           # no stats at all
])
def test_the_provider_of_each_post(owner_connected, verified, simulated_on, source):
    assert stats.choose_source(owner_connected=owner_connected, verified=verified, simulated_on=simulated_on) == source


def test_each_source_has_its_provider():
    assert isinstance(stats.provider_for("simulated"), stats.SimulatedProvider)
    assert isinstance(stats.provider_for("tiktok"), stats.TikTokNotAvailable)
    assert stats.provider_for(None) is None


def test_tiktok_says_clearly_that_it_is_not_available_yet():
    tiktok = stats.provider_for("tiktok")
    assert tiktok.source == "tiktok"
    results = tiktok.fetch([post("111", post_id=1), post("222", post_id=2)])
    assert set(results) == {1, 2}
    for result in results.values():
        assert isinstance(result, stats.FetchError)                 # never a simulated number labelled "TikTok"
        assert result.code == "tiktok_not_available"
        assert "not available yet" in result.detail and "BE-08" in result.detail


# --- manual refresh: at most once a minute per post (US-05 AC4) -----------------------------------------------------

@pytest.mark.parametrize("seconds_ago, wait", [
    (None, 0),          # never refreshed
    (0, 60),
    (1, 59),
    (30, 30),
    (59, 1),
    (59.5, 1),          # rounded up: the countdown never says 0 while the server still refuses
    (60, 0),
    (61, 0),
    (3600, 0),
    (-30, 60),          # last refresh "in the future" (clocks apart): a full minute
])
def test_retry_after(seconds_ago, wait):
    last = None if seconds_ago is None else LINKED - timedelta(seconds=seconds_ago)
    assert stats.retry_after_s(last, LINKED) == wait


def test_the_limit_is_one_minute():
    assert stats.MANUAL_REFRESH_EVERY_S == 60


# --- what the types accept ------------------------------------------------------------------------------------------

def snapshot(**changes) -> stats.Snapshot:
    fields = dict(fetched_at=LINKED, views=10, likes=1, comments=0, shares=0, source="simulated") | changes
    return stats.Snapshot(**fields)


@pytest.mark.parametrize("changes", [
    {"views": -1}, {"likes": -5}, {"comments": 1.5}, {"shares": "3"}, {"views": True},
    {"source": "instagram"}, {"source": None},
    {"fetched_at": datetime(2026, 12, 12, 21, 0)},
])
def test_a_snapshot_refuses_impossible_values(changes):
    with pytest.raises(ValueError):
        snapshot(**changes)


def test_a_snapshot_accepts_both_sources_and_tiktoks_large_counts():
    assert snapshot(source="tiktok", views=2**63 - 1).views == 2**63 - 1     # view_count is int64 (BE-08)


def test_a_post_needs_a_timezone_aware_link_time():
    with pytest.raises(ValueError):
        stats.PostRef(id=1, video_id=VIDEO, linked_at=datetime(2026, 12, 12, 21, 0))


def test_gone_and_fetch_error_are_plain_values():
    assert stats.Gone() == stats.Gone()
    assert stats.FetchError("x", "y") == stats.FetchError("x", "y")


# --- the CLI --------------------------------------------------------------------------------------------------------

def test_the_cli_prints_the_curve(capsys):
    stats.main([VIDEO])
    out = capsys.readouterr().out
    assert "simulated" in out and "at linking" in out and "30 days" in out
    assert "4,303" in out                                  # the pinned number at linking


def test_the_cli_needs_one_video_id():
    with pytest.raises(SystemExit):
        stats.main([])
