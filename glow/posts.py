"""Linking the TikTok post a fan made with their GLOW clip (BE-06, US-04): the link checks, no database and no route.

GLOW never posts (team decision Q6). The fan posts the clip, then pastes the link (or TikTok's whole share text):

    check_link(text) -> TikTokVideo
      1. find_url(text)            the first URL in the text
      2. parse_link(url)           only TikTok's own hosts; a video gives the canonical https://www.tiktok.com/@<user>/video/<id>
      3. resolve_short_link(link)  vm./vt. short links: at most 3 redirects, every one on TikTok's hosts, within 5 s
      4. oembed(canonical)         TikTok's public oEmbed: the card (author, caption, thumbnail) when it gives one
      5. page_check(canonical)     the video's own page: found (statusCode 0), not found (another code), or unknown

Since 2026-12-12 oEmbed answers a real video and a made-up id alike (no author), so the video's page decides, best
effort: not found is 422; found links the post with checked = True; unknown (a captcha, a changed page, a timeout)
links it anyway with checked = False. Perks count only checked or verified posts (BE-09).

SSRF guard: GLOW fetches only https URLs it rebuilt itself on TikTok's hosts (HOSTS), on the default port, with no
user-info. A redirect is never followed blindly: its target is checked like a pasted link before anything is fetched.

The network is one function, `get(url, timeout_s) -> Reply`, that must not follow redirects. `urllib_get` is the real
one (standard library only); tests pass fakes, so they never touch the network.

Errors are ApiErrors in GLOW's format (glow/errors.py); the web app shows them in Romanian:

    400 not_a_tiktok_video        no TikTok video link in the text (another site, a profile, a photo post, a live)
    422 tiktok_video_unavailable  TikTok says no: private, removed (the page's statusCode), or no video behind a short link
    504 tiktok_unreachable        TikTok does not answer within 5 s, the network fails, or TikTok is down (5xx, 429)
"""
from __future__ import annotations

import http.client
import json
import logging
import re
import urllib.error
import urllib.request
from dataclasses import dataclass
from time import monotonic
from typing import Callable, NamedTuple
from urllib.parse import urlencode, urljoin, urlsplit

from glow.errors import ApiError

logger = logging.getLogger("uvicorn.error").getChild("glow.posts")

MAIN_HOSTS = {"tiktok.com", "www.tiktok.com", "m.tiktok.com"}
SHORT_HOSTS = {"vm.tiktok.com", "vt.tiktok.com"}       # the app's share links: https://vm.tiktok.com/ZMh1a2b3c/
HOSTS = MAIN_HOSTS | SHORT_HOSTS                         # the only hosts GLOW accepts, and the only ones it fetches
OEMBED_URL = "https://www.tiktok.com/oembed"
TIMEOUT_S = 5.0          # the short-link chain gets 5 s in all, and the oEmbed check its own 5 s (US-04 AC6)
MAX_REDIRECTS = 3
MAX_TEXT_CHARS = 2000    # a pasted share text is a few hundred characters
MAX_BODY_BYTES = 1024 * 1024  # a video's page is about 400 kB (its statusCode near 380 kB); an oEmbed answer a few kB
PAGE_DATA = re.compile(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__" type="application/json">(.*?)</script>', re.S)
USER_AGENT = "GLOW-link-check/1.0"

HANDLE = r"[A-Za-z0-9._]{1,64}"                                    # a TikTok @handle
VIDEO_PATH = re.compile(rf"/@(?P<user>{HANDLE})/video/(?P<video_id>[0-9]{{1,20}})/?")
SHORT_CODE_PATH = re.compile(r"/[A-Za-z0-9]{3,32}/?")             # vm.tiktok.com/ZMh1a2b3c/
MAIN_SHORT_PATH = re.compile(r"/t/[A-Za-z0-9]{3,32}/?"            # www.tiktok.com/t/ZT8abcdef/
                             r"|/v/[0-9]{1,20}(?:\.html)?/?")     # m.tiktok.com/v/7312345678901234567.html
REDIRECTS = {301, 302, 303, 307, 308}

# The first URL in a text: with its scheme, or a TikTok link typed without one ("tiktok.com/@ana/video/731...").
# A URL is made of RFC 3986's characters only, so an emoji, a diacritic or a quote glued to it is not part of it.
URL_CHARS = r"[A-Za-z0-9\-._~:/?#\[\]@!$&()*+,;=%]"
URL_IN_TEXT = re.compile(rf"https?://{URL_CHARS}+|(?<![\w.@/-])(?:(?:www|m|vm|vt)\.)?tiktok\.com/{URL_CHARS}*",
                         re.IGNORECASE)
TRAILING_PUNCTUATION = ".,;:!?)]}'\"»”’…"


class Reply(NamedTuple):
    """What one GET answered: the HTTP status, the Location header (redirects) and the body (urllib_get reads at most
    MAX_BODY_BYTES + 1 bytes, so a longer body shows it was cut)."""
    status: int
    location: str | None = None
    body: bytes = b""


Get = Callable[[str, float], Reply]   # get(url, timeout_s): one GET, redirects NOT followed; raises OSError on failure


@dataclass(frozen=True)
class Link:
    """A link on TikTok's hosts that GLOW accepts: a video (user and video_id set), or a short link to resolve first.
    `url` is rebuilt by GLOW: https, an allowed host, no port, user-info, query or fragment."""
    url: str
    user: str | None = None
    video_id: str | None = None

    @property
    def is_video(self) -> bool:
        return self.video_id is not None

    @property
    def canonical(self) -> str:
        """The form GLOW stores: https://www.tiktok.com/@<user>/video/<video_id>."""
        return f"https://www.tiktok.com/@{self.user}/video/{self.video_id}"


@dataclass(frozen=True)
class TikTokVideo:
    """A checked TikTok video: what a linked post shows on its card (thumbnail, @author, caption, link)."""
    url: str                    # canonical
    video_id: str
    author_name: str
    author_url: str | None
    title: str                  # the post's caption ("" when it has none)
    thumbnail_url: str | None
    checked: bool = False       # the video's own page confirmed it exists (page_check found it)


class PageCheck(NamedTuple):
    """What the video's page says: "found" (with the author's @handle and the caption), "not_found", or "unknown"
    (with the reason, for the log)."""
    outcome: str
    author: str = ""
    caption: str = ""
    reason: str = ""


def not_a_tiktok_video(detail: str = "this is not a link to a TikTok video") -> ApiError:
    return ApiError(400, "not_a_tiktok_video", detail)


def tiktok_video_unavailable(detail: str = "TikTok does not show this video: is it public?") -> ApiError:
    return ApiError(422, "tiktok_video_unavailable", detail)


def tiktok_unreachable(detail: str = "TikTok did not answer, try again") -> ApiError:
    return ApiError(504, "tiktok_unreachable", detail)


# --- 1. the URL in the pasted text ----------------------------------------------------------------------------------

def find_url(text: str) -> str:
    """The first URL in `text`, without the punctuation around it. A TikTok link typed without https:// gets it.
    400 not_a_tiktok_video when there is none."""
    if not isinstance(text, str) or len(text) > MAX_TEXT_CHARS:
        raise not_a_tiktok_video("paste the link of the TikTok video")
    match = URL_IN_TEXT.search(text)
    if not match:
        raise not_a_tiktok_video("there is no link in the text")
    url = match.group(0).rstrip(TRAILING_PUNCTUATION)
    return url if re.match(r"https?://", url, re.IGNORECASE) else "https://" + url


# --- 2. TikTok's hosts only; video or short link ---------------------------------------------------------------------

def parse_link(url: str) -> Link:
    """Accept `url` only on TikTok's own hosts and only as a video or a short link. 400 not_a_tiktok_video otherwise:
    another site, a lookalike (tiktok.com.evil.com, eviltiktok.com, https://tiktok.com@evil.com), or a TikTok page
    that is not a video (a profile, a photo post, a live)."""
    try:
        parts = urlsplit(url)
        port = parts.port
    except ValueError:                                  # e.g. "https://[" or a port that is not a number
        raise not_a_tiktok_video() from None
    host = parts.hostname or ""
    if (parts.scheme.lower() not in ("http", "https") or "@" in parts.netloc or port not in (None, 80, 443)
            or host not in HOSTS):
        raise not_a_tiktok_video("only tiktok.com links are accepted")

    video = VIDEO_PATH.fullmatch(parts.path)
    if video:
        return Link(f"https://{host}{parts.path}", user=video["user"], video_id=video["video_id"])
    short_path = SHORT_CODE_PATH if host in SHORT_HOSTS else MAIN_SHORT_PATH
    if short_path.fullmatch(parts.path):
        return Link(f"https://{host}{parts.path}")     # the query of a short link is tracking only: dropped
    raise not_a_tiktok_video("this TikTok link is not a video (a profile, a photo post or a live?)")


# --- 3. short links --------------------------------------------------------------------------------------------------

def resolve_short_link(link: Link, get: Get | None = None) -> Link:
    """Follow a short link to its video: at most 3 redirects, each target checked with parse_link BEFORE it is fetched,
    so GLOW never leaves TikTok's hosts. The whole chain gets 5 s.

    A redirect away from TikTok or to a page that is not a video is 400; TikTok refusing (404) or never redirecting to
    a video is 422; a timeout, a network failure or TikTok being down is 504."""
    if link.is_video:
        return link
    deadline = monotonic() + TIMEOUT_S
    url = link.url
    for _ in range(MAX_REDIRECTS):
        reply = _get(get or urllib_get, url, deadline)
        if reply.status not in REDIRECTS or not reply.location:
            raise _refused(reply.status, "TikTok shows no video behind this short link")
        try:
            target = parse_link(urljoin(url, reply.location))
        except ApiError:
            raise not_a_tiktok_video("this short link does not lead to a TikTok video") from None
        if target.is_video:
            return target
        url = target.url
    raise tiktok_video_unavailable(f"this short link does not lead to a video within {MAX_REDIRECTS} redirects")


# --- 4. oEmbed -------------------------------------------------------------------------------------------------------

def oembed(canonical: str, get: Get | None = None) -> dict:
    """Ask TikTok's public oEmbed (no key) for the video's card: author_name, author_url, title and thumbnail_url, each
    empty when oEmbed does not give it. 422 when TikTok refuses (4xx), 504 when it cannot answer or its answer cannot
    be read. An answer without an author is not a refusal: today oEmbed gives none for real videos either."""
    url = f"{OEMBED_URL}?{urlencode({'url': canonical})}"
    reply = _get(get or urllib_get, url, monotonic() + TIMEOUT_S)
    if reply.status != 200:
        raise _refused(reply.status, "TikTok does not show this video: is it public?")
    try:
        data = json.loads(reply.body)
    except ValueError:                                  # not JSON (e.g. an HTML page): TikTok did not answer properly
        data = None
    if not isinstance(data, dict):
        raise tiktok_unreachable("TikTok's answer could not be read, try again")
    return {
        "author_name": _text(data.get("author_name"), 200),
        "author_url": _tiktok_url(data.get("author_url")),
        "title": _text(data.get("title"), 4000),
        "thumbnail_url": _https_url(data.get("thumbnail_url")),
    }


# --- 5. the video's page ---------------------------------------------------------------------------------------------

def page_check(link: Link, get: Get | None = None) -> PageCheck:
    """Read the video's own page (the canonical www.tiktok.com URL, redirects not followed, 5 s, at most 1 MiB) and
    its data script: webapp.video-detail.statusCode is 0 for a public video and another number (10204: "item doesn't
    exist") otherwise. The author comes from that video's own data (itemInfo.itemStruct.author), never from another
    part of the page. Never raises for TikTok's answers: whatever GLOW cannot read is "unknown"."""
    try:
        reply = _get(get or urllib_get, link.canonical, monotonic() + TIMEOUT_S)
    except ApiError as error:                           # timeout, network failure
        return PageCheck("unknown", reason=error.detail)
    if reply.status != 200:
        return PageCheck("unknown", reason=f"the page answered {reply.status}")
    if len(reply.body) > MAX_BODY_BYTES:
        return PageCheck("unknown", reason=f"the page is over {MAX_BODY_BYTES // (1024 * 1024)} MiB")
    script = PAGE_DATA.search(reply.body.decode("utf-8", "replace"))
    try:
        detail = json.loads(script.group(1))["__DEFAULT_SCOPE__"]["webapp.video-detail"] if script else None
    except (ValueError, KeyError, TypeError):
        detail = None
    status = detail.get("statusCode") if isinstance(detail, dict) else None
    if type(status) is not int:                         # a captcha, or TikTok changed its page
        return PageCheck("unknown", reason="no statusCode for the video on the page")
    if status != 0:
        return PageCheck("not_found", reason=f"statusCode {status}")
    item = (detail.get("itemInfo") or {}).get("itemStruct") or {}
    if not isinstance(item, dict) or str(item.get("id")) != link.video_id:
        return PageCheck("unknown", reason="statusCode 0 but not this video's data")
    author = item.get("author") if isinstance(item.get("author"), dict) else {}
    handle = _text(author.get("uniqueId"), 64)
    return PageCheck("found", author=handle if re.fullmatch(HANDLE, handle) else "", caption=_text(item.get("desc"), 4000))


# --- all of it -------------------------------------------------------------------------------------------------------

def check_link(text: str, get: Get | None = None) -> TikTokVideo:
    """The whole check for a pasted text: find the link, resolve a short link, ask oEmbed, read the video's page.
    Nothing is fetched for a text without a TikTok video link. A page that says the video does not exist is 422; a
    page GLOW cannot read links the post anyway, unchecked (the reason goes to the log, never the page)."""
    link = resolve_short_link(parse_link(find_url(text)), get)
    card = oembed(link.canonical, get)
    page = page_check(link, get)
    if page.outcome == "not_found":
        raise tiktok_video_unavailable(f"TikTok does not show this video: is it public? ({page.reason})")
    if page.outcome == "unknown":
        logger.warning("TikTok video %s linked unchecked: %s", link.video_id, page.reason)
    if page.author and not card["author_name"]:
        card["author_name"] = page.author
        card["author_url"] = card["author_url"] or f"https://www.tiktok.com/@{page.author}"
    card["title"] = card["title"] or page.caption
    return TikTokVideo(url=link.canonical, video_id=link.video_id, **card, checked=page.outcome == "found")


# --- the network -----------------------------------------------------------------------------------------------------

class _ReturnRedirects(urllib.request.HTTPRedirectHandler):
    """Never follow a redirect: hand it back (as an HTTPError) so resolve_short_link checks the target first."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


_opener = urllib.request.build_opener(_ReturnRedirects)


def urllib_get(url: str, timeout_s: float) -> Reply:
    """One GET with the standard library, redirects not followed. Raises OSError (URLError, TimeoutError) when the
    network fails; an HTTP error status is returned, not raised."""
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    try:
        with _opener.open(request, timeout=timeout_s) as response:
            return Reply(response.status, response.headers.get("Location"), response.read(MAX_BODY_BYTES + 1))
    except urllib.error.HTTPError as error:             # 3xx (returned, not followed), 4xx, 5xx
        with error:
            return Reply(error.code, error.headers.get("Location") if error.headers else None)


def _get(get: Get, url: str, deadline: float) -> Reply:
    """The only way this module goes on the network: TikTok's hosts only, within the time left until `deadline`."""
    if urlsplit(url).hostname not in HOSTS:
        raise ValueError("posts only fetches TikTok's hosts")   # a bug, never a fan's input: every URL is rebuilt
    left = deadline - monotonic()
    if left <= 0:
        raise tiktok_unreachable(f"TikTok did not answer within {TIMEOUT_S:.0f} s, try again")
    try:
        return get(url, left)
    except (OSError, http.client.HTTPException) as error:   # timeout, DNS, refused, reset, a broken answer
        logger.warning("TikTok unreachable: %s", type(error).__name__)
        raise tiktok_unreachable() from error


def _refused(status: int, detail: str) -> ApiError:
    """An answer that is not the one expected. TikTok busy or down (408, 429, 5xx) is 504, so the fan tries again;
    anything else (404, 400, 403, a page instead of a redirect) means TikTok says no: 422."""
    if status in (408, 429) or status >= 500:
        return tiktok_unreachable(f"TikTok answered {status}, try again")
    return tiktok_video_unavailable(f"{detail} (TikTok answered {status})")


def _text(value, limit: int) -> str:
    return value.strip()[:limit] if isinstance(value, str) else ""


def _https_url(value) -> str | None:
    """Keep a URL from TikTok's answer only when it is plain https (the web app puts it in an <img> or a link)."""
    return value if isinstance(value, str) and value.startswith("https://") and len(value) <= 2048 else None


def _tiktok_url(value) -> str | None:
    """Keep the author's profile URL only when it is https on TikTok's hosts."""
    url = _https_url(value)
    if not url:
        return None
    parts = urlsplit(url)
    return url if parts.hostname in HOSTS and "@" not in parts.netloc else None
