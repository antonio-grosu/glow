"""Linking a TikTok post to a clip (glow/posts.py, BE-06, US-04): finding the link in a pasted text, TikTok's hosts
only, the canonical form, short links resolved without ever leaving TikTok, the oEmbed check, and every error code.

No network: the TikTok side is a fake `get` function. The default fetcher (urllib_get) is only tested against a small
HTTP server on 127.0.0.1, to show that it never follows a redirect by itself."""
import http.client
import json
import socket
import ssl
import threading
import time
import urllib.error
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from glow import posts
from glow.errors import ApiError
from glow.posts import Reply

VIDEO_ID = "7312345678901234567"
CANONICAL = f"https://www.tiktok.com/@ana.pop/video/{VIDEO_ID}"
OEMBED_OF_CANONICAL = ("https://www.tiktok.com/oembed?url="
                       "https%3A%2F%2Fwww.tiktok.com%2F%40ana.pop%2Fvideo%2F7312345678901234567")
SHORT = "https://vm.tiktok.com/ZMh1a2b3c/"
THUMBNAIL = ("https://p16-sign-va.tiktokcdn.com/obj/tos-maliva-p-0068/oQAbc~tplv-noop.image"
             "?x-expires=1797120000&x-signature=xyz")
# Shaped like TikTok's real oEmbed answer (developers.tiktok.com/doc/embed-videos), festival content made up.
OEMBED_ANSWER = {
    "version": "1.0", "type": "video", "provider_name": "TikTok", "provider_url": "https://www.tiktok.com",
    "title": "POV: drop-ul la Beach, Please! și tot Costineștiul sare 🔥 #beachplease",
    "author_name": "Ana Pop", "author_url": "https://www.tiktok.com/@ana.pop", "author_unique_id": "ana.pop",
    "thumbnail_url": THUMBNAIL, "thumbnail_width": 576, "thumbnail_height": 1024,
    "html": f'<blockquote class="tiktok-embed" cite="{CANONICAL}" data-video-id="{VIDEO_ID}"></blockquote>',
    "embed_product_id": VIDEO_ID, "embed_type": "video", "width": "100%", "height": "100%",
}
CARD = {"author_name": "Ana Pop", "author_url": "https://www.tiktok.com/@ana.pop",
        "title": "POV: drop-ul la Beach, Please! și tot Costineștiul sare 🔥 #beachplease", "thumbnail_url": THUMBNAIL}


def ok_json(data) -> Reply:
    return Reply(200, None, json.dumps(data).encode())


# oEmbed's answer on 2026-12-12 for a real video and a made-up id alike: no author, no title, no thumbnail.
BARE_OEMBED = {"version": "1.0", "type": "video", "width": "325", "height": "578", "provider_url": "https://www.tiktok.com",
               "provider_name": "TikTok", "embed_product_id": VIDEO_ID, "embed_type": "video",
               "html": f'<iframe src="https://www.tiktok.com/player/v1/{VIDEO_ID}"></iframe>'}


def tiktok_page(detail: dict | None, before: str = "", scope: dict | None = None) -> bytes:
    """A small synthetic page shaped like a TikTok video page: HTML around one data script whose
    __DEFAULT_SCOPE__["webapp.video-detail"] is `detail`. `scope` adds other parts, `before` text ahead of the script.
    Never a real TikTok page."""
    parts = {"webapp.app-context": {"language": "ro-RO", "user": {"uniqueId": "decoy.viewer"}}, **(scope or {})}
    if detail is not None:
        parts["webapp.video-detail"] = detail
    data = json.dumps({"__DEFAULT_SCOPE__": parts})
    return (f'<!DOCTYPE html><html><head><title>TikTok</title></head><body>{before}'
            f'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">{data}</script>'
            f'</body></html>').encode()


def found_detail(video_id: str = VIDEO_ID, handle: str = "ana.pop") -> dict:
    return {"statusCode": 0, "statusMsg": "", "itemInfo": {"itemStruct": {
        "id": video_id, "desc": "POV: refrenul cu tot Costineștiul #beachplease",
        "author": {"uniqueId": handle, "nickname": "Ana Pop", "privateAccount": False}}}}


FOUND_PAGE = Reply(200, None, tiktok_page(found_detail()))
MISSING_PAGE = Reply(200, None, tiktok_page({"statusCode": 10204, "statusMsg": "item doesn't exist"}))


class FakeTikTok:
    """Stands in for the network: answers each URL from a dict (a Reply, or an exception to raise) and records every
    URL and timeout it was asked for. A URL it does not know fails the test."""

    def __init__(self, answers: dict | None = None):
        self.answers = answers or {}
        self.calls: list[tuple[str, float]] = []

    def __call__(self, url: str, timeout_s: float) -> Reply:
        self.calls.append((url, timeout_s))
        if url not in self.answers:
            raise AssertionError(f"GLOW fetched a URL it should not: {url}")
        answer = self.answers[url]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    @property
    def urls(self) -> list[str]:
        return [url for url, _ in self.calls]


def error_of(call, *args, **kwargs) -> ApiError:
    with pytest.raises(ApiError) as caught:
        call(*args, **kwargs)
    assert isinstance(caught.value.detail, str) and caught.value.detail
    return caught.value


def assert_error(error: ApiError, status: int, code: str):
    assert (error.status, error.code) == (status, code), error.detail


# --- 1. finding the link in a pasted text ----------------------------------------------------------------------------

@pytest.mark.parametrize("text, url", [
    (CANONICAL, CANONICAL),
    # the app's share text: words, emoji and hashtags around the link
    (f"Uite ce am filmat la Beach, Please! 🔥 {SHORT} #beachplease #fyp", SHORT),
    (f"#beachplease #costinesti {SHORT}", SHORT),
    (f"{SHORT}\nTrimis din TikTok", SHORT),
    # tracking parameters stay here; parse_link drops them
    (f"{CANONICAL}?is_from_webapp=1&sender_device=pc", f"{CANONICAL}?is_from_webapp=1&sender_device=pc"),
    # punctuation and quotes around the link are not part of it
    (f"{SHORT}.", SHORT), (f"{SHORT},", SHORT), (f"{SHORT}!", SHORT), (f"{SHORT}?", SHORT), (f"{SHORT};", SHORT),
    (f"{SHORT}...", SHORT), (f"{SHORT}…", SHORT), (f"({SHORT})", SHORT), (f"[{SHORT}]", SHORT),
    (f"<{SHORT}>", SHORT), (f'"{SHORT}"', SHORT), (f"'{SHORT}'", SHORT), (f"„{SHORT}”", SHORT), (f"«{SHORT}»", SHORT),
    (f"{CANONICAL}).", CANONICAL), (f"linkul: {CANONICAL}, mersi", CANONICAL),
    # an emoji or a diacritic glued to the link
    (f"{SHORT}🔥🔥", SHORT), (f"{CANONICAL}ăă", CANONICAL),
    # several URLs: the first one
    (f"{SHORT} și https://vt.tiktok.com/ZSYxw9Abc/", SHORT),
    (f"https://www.instagram.com/reel/C0abc/ {SHORT}", "https://www.instagram.com/reel/C0abc/"),
    # typed without https://
    (f"tiktok.com/@ana.pop/video/{VIDEO_ID}", f"https://tiktok.com/@ana.pop/video/{VIDEO_ID}"),
    (f"linkul: www.tiktok.com/@ana.pop/video/{VIDEO_ID}.", f"https://www.tiktok.com/@ana.pop/video/{VIDEO_ID}"),
    ("vm.tiktok.com/ZMh1a2b3c/", SHORT),
    # the scheme in capitals
    ("HTTPS://VM.TIKTOK.COM/ZMh1a2b3c/", "HTTPS://VM.TIKTOK.COM/ZMh1a2b3c/"),
])
def test_the_first_url_is_found_in_the_text(text, url):
    assert posts.find_url(text) == url


@pytest.mark.parametrize("text", [
    "", "   ", "Am postat clipul, e pe contul meu", "tiktok", "@ana.pop", None, 123, ["https://vm.tiktok.com/ZM1/"],
    "x" * 2001 + SHORT,                         # far longer than any share text
    f"eviltiktok.com/@ana.pop/video/{VIDEO_ID}",  # typed without a scheme: only TikTok's own hosts count as links
    f"tiktok.com.evil.com/@ana.pop/video/{VIDEO_ID}",
    f"evil.tiktok.com/@ana.pop/video/{VIDEO_ID}",
])
def test_a_text_without_a_link_is_not_a_tiktok_video(text):
    assert_error(error_of(posts.find_url, text), 400, "not_a_tiktok_video")


# --- 2. TikTok's hosts only; canonical form ------------------------------------------------------------------------

@pytest.mark.parametrize("url", [
    CANONICAL,
    f"{CANONICAL}?is_from_webapp=1&sender_device=pc",                                   # desktop browser
    f"{CANONICAL}?is_from_webapp=1&sender_device=pc&web_id=7311111111111111111",
    f"{CANONICAL}?_t=8iXyZ123abc&_r=1",                                                 # the app's "copy link"
    f"{CANONICAL}?lang=ro-RO",
    f"{CANONICAL}#comments",
    f"{CANONICAL}/",
    f"https://m.tiktok.com/@ana.pop/video/{VIDEO_ID}?_r=1&_d=secCgYIASAHKAE&checksum=abc&sec_user_id=MS4wLjAB"
    f"&share_app_id=1233&share_item_id={VIDEO_ID}",                                     # mobile browser
    f"https://tiktok.com/@ana.pop/video/{VIDEO_ID}",
    f"http://www.tiktok.com/@ana.pop/video/{VIDEO_ID}",
    f"https://www.tiktok.com:443/@ana.pop/video/{VIDEO_ID}",
    f"https://WWW.TikTok.COM/@ana.pop/video/{VIDEO_ID}",
])
def test_a_video_link_gives_the_canonical_form_and_the_video_id(url):
    link = posts.parse_link(url)
    assert link.is_video
    assert (link.canonical, link.user, link.video_id) == (CANONICAL, "ana.pop", VIDEO_ID)


def test_usernames_keep_their_dots_underscores_and_digits():
    link = posts.parse_link(f"https://www.tiktok.com/@beach_please.2026/video/{VIDEO_ID}")
    assert link.canonical == f"https://www.tiktok.com/@beach_please.2026/video/{VIDEO_ID}"


@pytest.mark.parametrize("url, rebuilt", [
    (SHORT, SHORT),
    ("https://vm.tiktok.com/ZMh1a2b3c", "https://vm.tiktok.com/ZMh1a2b3c"),
    ("https://vt.tiktok.com/ZSYxw9Abc/", "https://vt.tiktok.com/ZSYxw9Abc/"),
    ("http://vm.tiktok.com/ZMh1a2b3c/", SHORT),                                        # always fetched over https
    ("https://vm.tiktok.com/ZMh1a2b3c/?k=1&_r=1", SHORT),                              # query dropped
    ("https://www.tiktok.com/t/ZT8abcdEf/", "https://www.tiktok.com/t/ZT8abcdEf/"),
    (f"https://m.tiktok.com/v/{VIDEO_ID}.html?u_code=abc&preview_pb=0", f"https://m.tiktok.com/v/{VIDEO_ID}.html"),
])
def test_a_short_link_is_kept_for_resolving(url, rebuilt):
    link = posts.parse_link(url)
    assert not link.is_video
    assert link.url == rebuilt


@pytest.mark.parametrize("url", [
    # lookalike hosts
    f"https://tiktok.com.evil.com/@ana.pop/video/{VIDEO_ID}",
    f"https://www.tiktok.com.evil.com/@ana.pop/video/{VIDEO_ID}",
    "https://vm.tiktok.com.evil.com/ZMh1a2b3c/",
    f"https://eviltiktok.com/@ana.pop/video/{VIDEO_ID}",
    f"https://evil-tiktok.com/@ana.pop/video/{VIDEO_ID}",
    f"https://tiktok.co/@ana.pop/video/{VIDEO_ID}",
    f"https://tiktokv.com/@ana.pop/video/{VIDEO_ID}",
    f"https://www.tiktok.com./@ana.pop/video/{VIDEO_ID}",
    f"https://www.tíktok.com/@ana.pop/video/{VIDEO_ID}",
    f"https://xn--tktok-rta.com/@ana.pop/video/{VIDEO_ID}",
    # tiktok.com only in the path or the query of another host
    f"https://evil.com/tiktok.com/@ana.pop/video/{VIDEO_ID}",
    f"https://evil.com/?u=https://www.tiktok.com/@ana.pop/video/{VIDEO_ID}",
    # user-info tricks, whichever side of the @ TikTok is on
    f"https://tiktok.com@evil.com/@ana.pop/video/{VIDEO_ID}",
    "https://www.tiktok.com@evil.com/",
    f"https://evil.com@www.tiktok.com/@ana.pop/video/{VIDEO_ID}",
    f"https://:@www.tiktok.com/@ana.pop/video/{VIDEO_ID}",
    f"https://www.tiktok.com\\@evil.com/@ana.pop/video/{VIDEO_ID}",
    # another port, another scheme, an address, a broken URL
    f"https://www.tiktok.com:8443/@ana.pop/video/{VIDEO_ID}",
    f"https://www.tiktok.com:abc/@ana.pop/video/{VIDEO_ID}",
    f"ftp://www.tiktok.com/@ana.pop/video/{VIDEO_ID}",
    "javascript://www.tiktok.com/%0aalert(1)",
    f"https://127.0.0.1/@ana.pop/video/{VIDEO_ID}",
    f"https://[::1]/@ana.pop/video/{VIDEO_ID}",
    "https://[www.tiktok.com/",
    # other platforms (US-04: out of scope)
    "https://www.instagram.com/reel/C0abc/",
    "https://youtube.com/shorts/dQw4w9WgXcQ",
])
def test_lookalikes_and_other_sites_are_refused(url):
    assert_error(error_of(posts.parse_link, url), 400, "not_a_tiktok_video")


@pytest.mark.parametrize("url", [
    "https://www.tiktok.com/@ana.pop",                                  # a profile
    "https://www.tiktok.com/@ana.pop/?lang=ro-RO",
    f"https://www.tiktok.com/@ana.pop/photo/{VIDEO_ID}",                # a photo post
    "https://www.tiktok.com/@ana.pop/live",                             # a live
    "https://www.tiktok.com/", "https://www.tiktok.com",                # the home page
    "https://www.tiktok.com/tag/beachplease",
    "https://www.tiktok.com/music/FE-N-7212345678901234567",
    "https://www.tiktok.com/discover/beach-please",
    f"https://www.tiktok.com/embed/v2/{VIDEO_ID}",
    "https://www.tiktok.com/@ana.pop/video/",                           # no id
    "https://www.tiktok.com/@ana.pop/video/73123abc",
    "https://www.tiktok.com/@ana.pop/video/731234567890123456789",      # 21 digits: not a TikTok id
    f"https://www.tiktok.com/@/video/{VIDEO_ID}",
    f"https://www.tiktok.com/@ana.pop/video/{VIDEO_ID}/comments",
    f"https://www.tiktok.com/@ana%2Epop/video/{VIDEO_ID}",
    "https://vm.tiktok.com/",                                           # short host without a code
    "https://vm.tiktok.com/ZMh1a2b3c/extra",
    "https://www.tiktok.com/ZMh1a2b3c/",                                # a short code on the main host
])
def test_a_tiktok_page_that_is_not_a_video_is_refused(url):
    assert_error(error_of(posts.parse_link, url), 400, "not_a_tiktok_video")


# --- 3. short links --------------------------------------------------------------------------------------------------

def resolve(url: str, tiktok: FakeTikTok) -> posts.Link:
    return posts.resolve_short_link(posts.parse_link(url), get=tiktok)


def test_a_video_link_needs_no_request():
    tiktok = FakeTikTok()
    assert resolve(CANONICAL, tiktok).canonical == CANONICAL
    assert tiktok.calls == []


@pytest.mark.parametrize("location", [
    f"{CANONICAL}?_t=8iXyZ123abc&_r=1",
    f"https://m.tiktok.com/@ana.pop/video/{VIDEO_ID}?_r=1&checksum=abc",
    f"http://www.tiktok.com/@ana.pop/video/{VIDEO_ID}",
    f"/@ana.pop/video/{VIDEO_ID}?_r=1",                                  # relative to vm.tiktok.com
])
def test_a_short_link_is_resolved_to_its_video_without_fetching_the_video(location):
    tiktok = FakeTikTok({SHORT: Reply(301, location)})
    link = resolve(SHORT, tiktok)
    assert (link.canonical, link.video_id) == (CANONICAL, VIDEO_ID)
    assert tiktok.urls == [SHORT]


def test_a_short_link_through_the_old_mobile_page_takes_two_redirects():
    mobile = f"https://m.tiktok.com/v/{VIDEO_ID}.html"
    tiktok = FakeTikTok({"https://vt.tiktok.com/ZSYxw9Abc/": Reply(302, f"{mobile}?u_code=abc&_r=1"),
                         mobile: Reply(302, f"{CANONICAL}?_r=1")})
    assert resolve("https://vt.tiktok.com/ZSYxw9Abc/", tiktok).canonical == CANONICAL
    assert tiktok.urls == ["https://vt.tiktok.com/ZSYxw9Abc/", mobile]   # the query of the hop is never sent


def test_three_redirects_are_followed():
    tiktok = FakeTikTok({SHORT: Reply(302, "https://www.tiktok.com/t/ZT1aaaaa/"),
                         "https://www.tiktok.com/t/ZT1aaaaa/": Reply(302, "https://www.tiktok.com/t/ZT2bbbbb/"),
                         "https://www.tiktok.com/t/ZT2bbbbb/": Reply(302, CANONICAL)})
    assert resolve(SHORT, tiktok).canonical == CANONICAL
    assert len(tiktok.calls) == 3


def test_a_fourth_redirect_is_not_followed():
    tiktok = FakeTikTok({SHORT: Reply(302, "https://www.tiktok.com/t/ZT1aaaaa/"),
                         "https://www.tiktok.com/t/ZT1aaaaa/": Reply(302, "https://www.tiktok.com/t/ZT2bbbbb/"),
                         "https://www.tiktok.com/t/ZT2bbbbb/": Reply(302, "https://www.tiktok.com/t/ZT3ccccc/")})
    assert_error(error_of(resolve, SHORT, tiktok), 422, "tiktok_video_unavailable")
    assert len(tiktok.calls) == 3                                        # ZT3ccccc is never fetched


def test_a_redirect_loop_stops_after_three_requests():
    tiktok = FakeTikTok({SHORT: Reply(302, SHORT)})
    assert_error(error_of(resolve, SHORT, tiktok), 422, "tiktok_video_unavailable")
    assert tiktok.urls == [SHORT] * 3


@pytest.mark.parametrize("location", [
    f"https://evil.com/@ana.pop/video/{VIDEO_ID}",
    f"https://tiktok.com.evil.com/@ana.pop/video/{VIDEO_ID}",
    f"https://eviltiktok.com/@ana.pop/video/{VIDEO_ID}",
    f"//evil.com/@ana.pop/video/{VIDEO_ID}",                            # scheme-relative
    "https://tiktok.com@evil.com/t/ZT8abcdEf/",
    "https://evil.com@www.tiktok.com/t/ZT8abcdEf/",
    "http://169.254.169.254/latest/meta-data/",                         # cloud metadata
    "http://127.0.0.1:8000/api/me",                                     # GLOW itself
    "http://localhost/t/ZT8abcdEf/",
    "https://www.tiktok.com:8080/t/ZT8abcdEf/",
    "file:///etc/passwd",
    "javascript:alert(1)",
])
def test_a_redirect_away_from_tiktok_is_never_followed(location):
    tiktok = FakeTikTok({SHORT: Reply(302, location)})
    assert_error(error_of(resolve, SHORT, tiktok), 400, "not_a_tiktok_video")
    assert tiktok.urls == [SHORT]


def test_a_redirect_away_from_tiktok_on_the_second_hop_is_never_followed():
    tiktok = FakeTikTok({SHORT: Reply(302, "https://www.tiktok.com/t/ZT8abcdEf/"),
                         "https://www.tiktok.com/t/ZT8abcdEf/": Reply(302, "https://evil.com/t/ZT8abcdEf/")})
    assert_error(error_of(resolve, SHORT, tiktok), 400, "not_a_tiktok_video")
    assert tiktok.urls == [SHORT, "https://www.tiktok.com/t/ZT8abcdEf/"]


@pytest.mark.parametrize("location", [
    "https://www.tiktok.com/@ana.pop",                                   # a shared profile
    f"https://www.tiktok.com/@ana.pop/photo/{VIDEO_ID}?_r=1",            # a shared photo post
    "https://www.tiktok.com/@ana.pop/live",
    "https://www.tiktok.com/",
])
def test_a_short_link_to_a_page_that_is_not_a_video_is_refused(location):
    tiktok = FakeTikTok({SHORT: Reply(302, location)})
    assert_error(error_of(resolve, SHORT, tiktok), 400, "not_a_tiktok_video")
    assert tiktok.urls == [SHORT]


@pytest.mark.parametrize("reply, status, code", [
    (Reply(404), 422, "tiktok_video_unavailable"),          # an unknown or expired code
    (Reply(410), 422, "tiktok_video_unavailable"),
    (Reply(400), 422, "tiktok_video_unavailable"),
    (Reply(403), 422, "tiktok_video_unavailable"),
    (Reply(200, None, b"<!DOCTYPE html><title>TikTok</title>"), 422, "tiktok_video_unavailable"),  # no redirect
    (Reply(302, None), 422, "tiktok_video_unavailable"),    # a redirect without a target
    (Reply(302, ""), 422, "tiktok_video_unavailable"),
    (Reply(408), 504, "tiktok_unreachable"),
    (Reply(429), 504, "tiktok_unreachable"),
    (Reply(500), 504, "tiktok_unreachable"),
    (Reply(502), 504, "tiktok_unreachable"),
    (Reply(503), 504, "tiktok_unreachable"),
])
def test_short_link_answers_map_to_the_contracts_errors(reply, status, code):
    assert_error(error_of(resolve, SHORT, FakeTikTok({SHORT: reply})), status, code)


NETWORK_FAILURES = [
    TimeoutError("timed out"),
    socket.timeout("timed out"),
    urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution")),
    urllib.error.URLError(TimeoutError("timed out")),
    ConnectionRefusedError(111, "Connection refused"),
    ConnectionResetError(104, "Connection reset by peer"),
    http.client.RemoteDisconnected("Remote end closed connection without response"),
    http.client.IncompleteRead(b"{\"auth", 200),
    http.client.BadStatusLine("garbage"),
    ssl.SSLError("bad handshake"),
]


@pytest.mark.parametrize("failure", NETWORK_FAILURES, ids=lambda e: type(e).__name__)
def test_a_network_failure_on_a_short_link_is_tiktok_unreachable(failure):
    error = error_of(resolve, SHORT, FakeTikTok({SHORT: failure}))
    assert_error(error, 504, "tiktok_unreachable")
    assert error.__cause__ is failure


def test_the_first_request_gets_5_seconds():
    tiktok = FakeTikTok({SHORT: Reply(302, CANONICAL)})
    resolve(SHORT, tiktok)
    (_, timeout_s), = tiktok.calls
    assert 4.9 < timeout_s <= posts.TIMEOUT_S == 5.0


def test_the_whole_short_link_chain_gets_5_seconds(monkeypatch):
    """Each hop gets only the time left; when the 5 s are spent, GLOW stops without another request."""
    clock = [1000.0]
    monkeypatch.setattr(posts, "monotonic", lambda: clock[0])
    hops = {SHORT: Reply(302, "https://www.tiktok.com/t/ZT1aaaaa/"),
            "https://www.tiktok.com/t/ZT1aaaaa/": Reply(302, "https://www.tiktok.com/t/ZT2bbbbb/")}
    asked = []

    def slow_tiktok(url, timeout_s):
        asked.append(timeout_s)
        clock[0] += 3.0                                     # every answer takes 3 s
        return hops[url]

    assert_error(error_of(posts.resolve_short_link, posts.parse_link(SHORT), get=slow_tiktok),
                 504, "tiktok_unreachable")
    assert asked == [5.0, 2.0]                              # the third hop is never asked for


# --- 4. oEmbed -------------------------------------------------------------------------------------------------------

def test_oembed_asks_tiktok_for_the_canonical_url_and_returns_the_card():
    tiktok = FakeTikTok({OEMBED_OF_CANONICAL: ok_json(OEMBED_ANSWER)})
    assert posts.oembed(CANONICAL, get=tiktok) == CARD
    (url, timeout_s), = tiktok.calls
    assert url == OEMBED_OF_CANONICAL and 4.9 < timeout_s <= 5.0


@pytest.mark.parametrize("reply, status, code", [
    (Reply(400, None, b'{"code":400,"message":"Something went wrong","data":{}}'), 422, "tiktok_video_unavailable"),
    (Reply(403), 422, "tiktok_video_unavailable"),
    (Reply(404, None, b'{"status_msg":"Video not found"}'), 422, "tiktok_video_unavailable"),
    (Reply(410), 422, "tiktok_video_unavailable"),
    (Reply(301, "https://www.tiktok.com/"), 422, "tiktok_video_unavailable"),   # a redirect is not followed
    # TikTok busy, down, or an answer that is not oEmbed's
    (Reply(408), 504, "tiktok_unreachable"),
    (Reply(429), 504, "tiktok_unreachable"),
    (Reply(500), 504, "tiktok_unreachable"),
    (Reply(503), 504, "tiktok_unreachable"),
    (Reply(200, None, b"<!DOCTYPE html><html><title>Verify to continue</title></html>"), 504, "tiktok_unreachable"),
    (Reply(200, None, b""), 504, "tiktok_unreachable"),
    (Reply(200, None, b"[1, 2]"), 504, "tiktok_unreachable"),
    (Reply(200, None, b'"video"'), 504, "tiktok_unreachable"),
    (Reply(200, None, b"\xff\xfe{"), 504, "tiktok_unreachable"),
    (Reply(200, None, b'{"author_name": "Ana Pop", "title": "cut sh'), 504, "tiktok_unreachable"),
])
def test_oembed_answers_map_to_the_contracts_errors(reply, status, code):
    assert_error(error_of(posts.oembed, CANONICAL, get=FakeTikTok({OEMBED_OF_CANONICAL: reply})), status, code)


@pytest.mark.parametrize("failure", NETWORK_FAILURES, ids=lambda e: type(e).__name__)
def test_a_network_failure_on_oembed_is_tiktok_unreachable(failure):
    error = error_of(posts.oembed, CANONICAL, get=FakeTikTok({OEMBED_OF_CANONICAL: failure}))
    assert_error(error, 504, "tiktok_unreachable")


@pytest.mark.parametrize("change, expected", [
    ({"title": None}, {"title": ""}),                                   # a post without a caption
    ({"title": 123}, {"title": ""}),
    ({"title": "  POV: refrenul  \n"}, {"title": "POV: refrenul"}),
    ({"title": "a" * 5000}, {"title": "a" * 4000}),
    ({"thumbnail_url": None}, {"thumbnail_url": None}),
    ({"thumbnail_url": "http://p16.tiktokcdn.com/x.jpg"}, {"thumbnail_url": None}),   # only https goes to the app
    ({"thumbnail_url": "javascript:alert(1)"}, {"thumbnail_url": None}),
    ({"thumbnail_url": "https://p16.tiktokcdn.com/" + "x" * 3000}, {"thumbnail_url": None}),
    ({"author_url": "https://evil.com/@ana.pop"}, {"author_url": None}),
    ({"author_url": "https://www.tiktok.com@evil.com/"}, {"author_url": None}),
    ({"author_url": None}, {"author_url": None}),
    ({"author_name": None}, {"author_name": ""}),                       # still a card: author_url names the author
])
def test_oembed_fields_are_cleaned(change, expected):
    answer = {**OEMBED_ANSWER, **{k: v for k, v in change.items() if v is not None}}
    for key in [k for k, v in change.items() if v is None]:
        answer.pop(key)
    card = posts.oembed(CANONICAL, get=FakeTikTok({OEMBED_OF_CANONICAL: ok_json(answer)}))
    assert card == {**CARD, **expected}


@pytest.mark.parametrize("answer", [BARE_OEMBED, {}, {"code": 400, "message": "Something went wrong", "data": {}},
                                    {"author_name": "  ", "author_url": "https://evil.com/@x"}])
def test_an_oembed_answer_without_author_is_not_a_refusal(answer):
    """oEmbed answers real videos without an author today: the page decides, so this is an empty card, not 422."""
    card = posts.oembed(CANONICAL, get=FakeTikTok({OEMBED_OF_CANONICAL: ok_json(answer)}))
    assert card == {"author_name": "", "author_url": None, "title": "", "thumbnail_url": None}


# --- 5. the video's page ---------------------------------------------------------------------------------------------

def check_page(reply) -> posts.PageCheck:
    return posts.page_check(posts.parse_link(CANONICAL), get=FakeTikTok({CANONICAL: reply}))


def test_a_public_video_is_found_with_its_author_from_its_own_data():
    decoys = {"webapp.related": {"itemList": [{"id": "7300000000000000000", "author": {"uniqueId": "someone.else"}}]}}
    page = tiktok_page(found_detail(), before='<div data-e2e="nav" data-user=\'"uniqueId":"decoy.html"\'></div>',
                       scope=decoys)
    assert check_page(Reply(200, None, page)) == posts.PageCheck(
        "found", author="ana.pop", caption="POV: refrenul cu tot Costineștiul #beachplease")


def test_the_page_is_asked_once_at_the_canonical_url_with_5_seconds():
    tiktok = FakeTikTok({CANONICAL: FOUND_PAGE})
    posts.page_check(posts.parse_link(f"https://m.tiktok.com/@ana.pop/video/{VIDEO_ID}?_r=1"), get=tiktok)
    (url, timeout_s), = tiktok.calls
    assert url == CANONICAL and 4.9 < timeout_s <= 5.0


@pytest.mark.parametrize("detail", [
    {"statusCode": 10204, "statusMsg": "item doesn't exist"},            # a made-up or removed video
    {"statusCode": 10222, "statusMsg": "author_secret"},                 # a private account
    {"statusCode": 10216, "statusMsg": ""},
    {"statusCode": -1},
])
def test_any_other_status_code_is_not_found(detail):
    page = check_page(Reply(200, None, tiktok_page(detail)))
    assert page.outcome == "not_found" and str(detail["statusCode"]) in page.reason


@pytest.mark.parametrize("reply", [
    Reply(200, None, b"<!DOCTYPE html><html><title>Verify to continue</title><div id=captcha></div></html>"),
    Reply(200, None, tiktok_page(None)),                                  # data script without the video part
    Reply(200, None, tiktok_page({"statusMsg": "ok"})),                   # no statusCode
    Reply(200, None, tiktok_page({"statusCode": "0"})),                   # not a number
    Reply(200, None, tiktok_page({"statusCode": True})),
    Reply(200, None, tiktok_page(found_detail(video_id="7399999999999999999"))),   # another video's data
    Reply(200, None, b'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">{"__DEF'),
    Reply(200, None, b'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">[1]</script>'),
    Reply(200, None, b'<html>"statusCode":0 "uniqueId":"ana.pop"</html>'),   # loose text is not the video's data
    Reply(200, None, b" " * (posts.MAX_BODY_BYTES + 1)),                    # over 1 MiB
    Reply(403), Reply(429), Reply(503),
    Reply(302, "https://www.tiktok.com/login"),                           # a redirect is not followed
    TimeoutError("timed out"),
    ConnectionResetError(104, "Connection reset by peer"),
], ids=lambda r: type(r).__name__ if isinstance(r, BaseException) else f"{r.status}-{len(r.body)}")
def test_a_page_glow_cannot_read_is_unknown(reply):
    page = check_page(reply)
    assert page.outcome == "unknown" and page.reason and page.author == ""


def test_a_handle_that_cannot_be_a_tiktok_handle_is_dropped():
    page = check_page(Reply(200, None, tiktok_page(found_detail(handle="ana pop/../x"))))
    assert (page.outcome, page.author) == ("found", "")


# --- all of it: check_link -------------------------------------------------------------------------------------------

def test_a_pasted_desktop_link_is_checked_with_oembed_and_the_page():
    tiktok = FakeTikTok({OEMBED_OF_CANONICAL: ok_json(OEMBED_ANSWER), CANONICAL: FOUND_PAGE})
    video = posts.check_link(f"{CANONICAL}?is_from_webapp=1&sender_device=pc", get=tiktok)
    assert video == posts.TikTokVideo(url=CANONICAL, video_id=VIDEO_ID, **CARD, checked=True)
    assert tiktok.urls == [OEMBED_OF_CANONICAL, CANONICAL]


def test_a_pasted_share_text_with_a_short_link_is_resolved_then_checked():
    tiktok = FakeTikTok({SHORT: Reply(301, f"https://www.tiktok.com/@ana.pop/video/{VIDEO_ID}?_t=8iX&_r=1"),
                         OEMBED_OF_CANONICAL: ok_json(OEMBED_ANSWER), CANONICAL: FOUND_PAGE})
    video = posts.check_link(f"Uite ce am filmat la Beach, Please! 🔥 {SHORT} #beachplease", get=tiktok)
    assert (video.url, video.video_id, video.author_name, video.checked) == (CANONICAL, VIDEO_ID, "Ana Pop", True)
    assert tiktok.urls == [SHORT, OEMBED_OF_CANONICAL, CANONICAL]
    assert all(timeout > 4.9 for _, timeout in tiktok.calls[1:])   # oEmbed and the page get their own 5 s each


def test_with_todays_bare_oembed_the_author_and_caption_come_from_the_page():
    tiktok = FakeTikTok({OEMBED_OF_CANONICAL: ok_json(BARE_OEMBED), CANONICAL: FOUND_PAGE})
    video = posts.check_link(CANONICAL, get=tiktok)
    assert video == posts.TikTokVideo(url=CANONICAL, video_id=VIDEO_ID, author_name="ana.pop",
                                      author_url="https://www.tiktok.com/@ana.pop",
                                      title="POV: refrenul cu tot Costineștiul #beachplease", thumbnail_url=None,
                                      checked=True)


def test_a_video_the_page_does_not_find_is_unavailable():
    tiktok = FakeTikTok({OEMBED_OF_CANONICAL: ok_json(BARE_OEMBED), CANONICAL: MISSING_PAGE})
    error = error_of(posts.check_link, CANONICAL, get=tiktok)
    assert_error(error, 422, "tiktok_video_unavailable")
    assert "10204" in error.detail


@pytest.mark.parametrize("page", [Reply(200, None, b"<html>captcha</html>"), Reply(503), TimeoutError("timed out")],
                         ids=["captcha", "503", "timeout"])
def test_a_page_glow_cannot_read_still_links_the_post_unchecked(page, caplog):
    tiktok = FakeTikTok({OEMBED_OF_CANONICAL: ok_json(BARE_OEMBED), CANONICAL: page})
    video = posts.check_link(CANONICAL, get=tiktok)
    assert (video.checked, video.author_name, video.video_id) == (False, "", VIDEO_ID)
    assert f"TikTok video {VIDEO_ID} linked unchecked" in caplog.text
    assert "captcha" not in caplog.text and "<html>" not in caplog.text     # the reason, never the page


@pytest.mark.parametrize("text", [
    "nu am încă link", f"https://www.instagram.com/reel/C0abc/ {SHORT}", "https://www.tiktok.com/@ana.pop",
    f"https://tiktok.com@evil.com/@ana.pop/video/{VIDEO_ID}", f"https://www.tiktok.com/@ana.pop/photo/{VIDEO_ID}",
])
def test_a_text_without_a_tiktok_video_link_fetches_nothing(text):
    tiktok = FakeTikTok()
    assert_error(error_of(posts.check_link, text, get=tiktok), 400, "not_a_tiktok_video")
    assert tiktok.calls == []


def test_a_private_or_removed_video_is_unavailable():
    tiktok = FakeTikTok({OEMBED_OF_CANONICAL: Reply(400, None, b'{"code":400,"message":"Something went wrong"}')})
    assert_error(error_of(posts.check_link, CANONICAL, get=tiktok), 422, "tiktok_video_unavailable")


def test_tiktok_not_answering_is_unreachable():
    tiktok = FakeTikTok({SHORT: TimeoutError("timed out")})
    assert_error(error_of(posts.check_link, SHORT, get=tiktok), 504, "tiktok_unreachable")
    assert tiktok.urls == [SHORT]                           # nothing after the failure


def test_only_tiktoks_hosts_can_ever_be_fetched():
    """The last guard, under every check above: a URL on another host never reaches `get`."""
    tiktok = FakeTikTok()
    with pytest.raises(ValueError):
        posts._get(tiktok, "https://evil.com/", posts.monotonic() + 5)
    assert tiktok.calls == []


# --- the default fetcher, against a server on 127.0.0.1 ------------------------------------------------------------

class LocalHandler(BaseHTTPRequestHandler):
    """/redirect -> 302 to /target; /oembed -> 200 JSON; /gone -> 404; /down -> 503; /silent -> answers after 2 s."""
    seen: list = []

    def do_GET(self):
        self.seen.append((self.path, self.headers.get("User-Agent")))
        if self.path == "/silent":
            time.sleep(2)
        answers = {"/redirect": (302, {"Location": "/target"}, b"moved"),
                   "/oembed": (200, {"Content-Type": "application/json"}, json.dumps(OEMBED_ANSWER).encode()),
                   "/gone": (404, {}, b'{"status_msg":"not found"}'),
                   "/down": (503, {}, b"busy")}
        status, headers, body = answers.get(self.path, (200, {}, b"target"))
        self.send_response(status)
        for name, value in {**headers, "Content-Length": str(len(body))}.items():
            self.send_header(name, value)
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass


@pytest.fixture
def local_server():
    LocalHandler.seen = []
    server = ThreadingHTTPServer(("127.0.0.1", 0), LocalHandler)
    server.daemon_threads = True
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}"
    server.shutdown()
    server.server_close()


def test_urllib_get_returns_a_redirect_instead_of_following_it(local_server):
    assert posts.urllib_get(f"{local_server}/redirect", 2) == Reply(302, "/target", b"")
    assert [path for path, _ in LocalHandler.seen] == ["/redirect"]     # /target was never asked for


def test_urllib_get_returns_the_body_and_sends_glows_user_agent(local_server):
    reply = posts.urllib_get(f"{local_server}/oembed", 2)
    assert (reply.status, json.loads(reply.body)) == (200, OEMBED_ANSWER)
    assert LocalHandler.seen == [("/oembed", posts.USER_AGENT)]


def test_urllib_get_returns_error_statuses_instead_of_raising(local_server):
    assert posts.urllib_get(f"{local_server}/gone", 2).status == 404
    assert posts.urllib_get(f"{local_server}/down", 2).status == 503


def test_urllib_get_reads_at_most_the_body_limit(local_server, monkeypatch):
    monkeypatch.setattr(posts, "MAX_BODY_BYTES", 10)
    assert len(posts.urllib_get(f"{local_server}/oembed", 2).body) == 11    # one more byte: the caller sees the cut


def test_urllib_get_gives_up_after_its_timeout(local_server):
    start = time.monotonic()
    with pytest.raises(OSError):
        posts.urllib_get(f"{local_server}/silent", 0.3)
    assert time.monotonic() - start < 1.5


def test_urllib_get_raises_when_nothing_listens():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]                       # a port that was free, and is closed again
    with pytest.raises(OSError):
        posts.urllib_get(f"http://127.0.0.1:{port}/oembed", 1)
