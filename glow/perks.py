"""Perks (BE-09, US-07), phase 1: the catalogue in data/perks.json and the rules that unlock its perks.

Pure code: no database and no HTTP route, so every rule can be tested on its own.

There are two kinds of perk:

- digital: GLOW applies it itself (`effect`: a badge, the priority lane, the "Ales de festival" credit);
- festival: a code the fan shows at the festival, which staff redeem once (glow/perk_codes.py).

A perk unlocks once per fan, on one rule GLOW can trust:

    first_post       the fan linked their first post of a GLOW clip from this festival (BE-06)
    staff_pick       a staff member approved one of the fan's clips for repost (BE-15)
    crew_edit        one of the fan's crews finished a combined edit (BE-13)
    nights           the fan has finished GLOW edits from N different nights of the festival
    views_at_least   a linked post's latest snapshot has N views. Real only on TikTok's own numbers for a post verified
                     on the fan's account (BE-08); on simulated stats the perk unlocks as DEMO

A linked post counts only when GLOW confirmed it: `checked` (BE-06 found the video on its TikTok page) or `verified`
(it is on the fan's connected TikTok account, BE-08). An unchecked post never unlocks anything, and posts made without
GLOW never count (team decision Q15). Only the perk's own festival counts. A placeholder perk (every festival perk
until the festival approves it, Q8b) always unlocks as DEMO, and staff never give a DEMO code.

Phase 2 (006_perks.sql and perks.evaluate) gathers the Facts from the database and stores what newly_unlocked()
returns with INSERT OR IGNORE, so a perk never unlocks twice and is never taken back:

    facts = perks.Facts("beachplease", posts=..., picks=..., crew_edits=..., edits=...)
    for unlock in perks.newly_unlocked(facts, already=<the fan's perk ids>):
        code = perks.code_for(perks.by_id()[unlock.perk_id])        # None for a digital perk

The priority lane's worker picks its next job with next_job(): priority first, but never two priority jobs in a row
while a normal one waits.
"""
from __future__ import annotations

import json
import re
import secrets
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from functools import cache
from pathlib import Path
from typing import TypeVar

from glow import festivals
from glow.perk_codes import CODE_ALPHABET, CODE_LENGTH

ROOT = Path(__file__).resolve().parent.parent
CATALOGUE = ROOT / "data" / "perks.json"

KINDS = ("digital", "festival")
EFFECTS = ("badge", "priority_lane", "staff_pick_credit")    # digital perks only: a festival perk has no effect
RULE_PARAMS = {                                              # each rule type and the one number it needs, if any
    "first_post": None,
    "staff_pick": None,
    "crew_edit": None,
    "nights": "nights",
    "views_at_least": "views",
}
UNITS = {"nights": "nights", "views_at_least": "views"}      # the rules with a progress bar
FIELDS = ("id", "festival", "kind", "effect", "title", "description", "rule", "placeholder")
PERK_ID = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")            # "bp-badge"
MAX_ID_CHARS = 40
MAX_TITLE_CHARS = 60
MAX_DESCRIPTION_CHARS = 240
TRUSTED_STATS = "tiktok"     # a snapshot's source GLOW can trust (glow/stats.py); "simulated" makes a DEMO unlock

# Minors use the app (CLAUDE.md §4 and §12): no perk offers alcohol, an age-restricted area, gambling or cash. This is
# a tripwire for the obvious words, not a review: a person still reads every perk before the festival approves it.
NOT_FOR_MINORS = re.compile(r"\b(?:alcool\w*|bere|berea|beri|cocktail\w*|shot\w*|vodk\w*|whisk\w*|tutun\w*|"
                            r"[țţt]ig[aă]r\w*|vape\w*|pariu\w*|cash|numerar|bani|banii)\b|18\s*\+", re.IGNORECASE)


class CatalogueError(ValueError):
    """data/perks.json cannot be used. The message names the file and the perk, and says what to fix."""


# --- the catalogue --------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Rule:
    """When a perk unlocks: its type, and N for `nights` (nights) and `views_at_least` (views)."""
    type: str
    target: int | None = None

    def as_dict(self) -> dict:
        """As the catalogue and GET /api/me/perks write it: {"type": "nights", "nights": 3}."""
        param = RULE_PARAMS[self.type]
        return {"type": self.type, param: self.target} if param else {"type": self.type}


@dataclass(frozen=True)
class Perk:
    """One perk of one festival's catalogue."""
    id: str
    festival: str
    kind: str                 # "digital" | "festival"
    effect: str | None        # "badge" | "priority_lane" | "staff_pick_credit"; None for a festival perk
    title: str
    description: str          # what it is and how to use it, in Romanian
    rule: Rule
    placeholder: bool = False # not approved by the festival yet (Q8b): it only ever unlocks as DEMO


def parse(entries: object, source: str = "data/perks.json") -> tuple[Perk, ...]:
    """The perks of a catalogue already read from JSON, checked one by one. CatalogueError at the first problem."""
    if not isinstance(entries, list):
        raise CatalogueError(f"{source}: the catalogue must be a JSON list of perks")
    perks: list[Perk] = []
    seen: set[str] = set()
    for number, entry in enumerate(entries, 1):
        perk = _perk(entry, number, source)
        if perk.id in seen:
            raise CatalogueError(f"{source}: perk '{perk.id}' is listed twice: every id must be unique")
        seen.add(perk.id)
        perks.append(perk)
    return tuple(perks)


def load(path: Path | str = CATALOGUE) -> tuple[Perk, ...]:
    """Read and check a catalogue file (data/perks.json by default). CatalogueError if it cannot be used."""
    path = Path(path)
    source = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else path.name
    try:
        entries = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as error:
        raise CatalogueError(f"{source}: not valid JSON (line {error.lineno}: {error.msg})") from None
    return parse(entries, source)


@cache
def catalogue() -> tuple[Perk, ...]:
    """The shipped catalogue, read once."""
    return load()


def by_id(perks: Iterable[Perk] | None = None) -> dict[str, Perk]:
    """The catalogue's perks by id."""
    return {perk.id: perk for perk in (catalogue() if perks is None else perks)}


def for_festival(festival: str, perks: Iterable[Perk] | None = None) -> list[Perk]:
    """The festival's perks, in catalogue order. Empty: the app shows "Perks în curând"."""
    return [perk for perk in (catalogue() if perks is None else perks) if perk.festival == festival]


def _perk(entry: object, number: int, source: str) -> Perk:
    """One catalogue entry as a Perk, or CatalogueError naming the perk's id (or its position, without a usable id)."""
    if not isinstance(entry, dict):
        raise CatalogueError(f"{source}: perk #{number} must be a JSON object")
    perk_id = entry.get("id")
    if not isinstance(perk_id, str) or len(perk_id) > MAX_ID_CHARS or not PERK_ID.fullmatch(perk_id):
        raise CatalogueError(f"{source}: perk #{number} needs an id of lower-case letters, digits and dashes "
                             f"(at most {MAX_ID_CHARS} characters, like 'bp-badge'), not {perk_id!r}")

    def bad(problem: str) -> CatalogueError:
        return CatalogueError(f"{source}: perk '{perk_id}': {problem}")

    unknown = sorted(set(entry) - set(FIELDS))
    if unknown:
        raise bad(f"unknown field {', '.join(map(repr, unknown))}: the fields are {', '.join(FIELDS)}")
    festival = entry.get("festival")
    if not isinstance(festival, str) or festival not in festivals.BY_ID:
        raise bad(f"unknown festival {festival!r}: use one of {', '.join(festivals.BY_ID)}")
    kind = entry.get("kind")
    if kind not in KINDS:
        raise bad(f"unknown kind {kind!r}: use {' or '.join(KINDS)}")
    effect = entry.get("effect")
    if kind == "digital" and effect not in EFFECTS:
        raise bad(f"a digital perk needs an effect, one of {', '.join(EFFECTS)}; not {effect!r}")
    if kind == "festival" and effect is not None:
        raise bad(f"a festival perk has no effect (staff give it at the festival); remove {effect!r}")
    title = _text(entry, "title", MAX_TITLE_CHARS, bad)
    description = _text(entry, "description", MAX_DESCRIPTION_CHARS, bad)
    rule = _rule(entry.get("rule"), bad)
    if effect == "staff_pick_credit" and rule.type != "staff_pick":
        raise bad(f"the staff_pick_credit effect marks a picked clip: it needs the staff_pick rule, not {rule.type}")
    placeholder = entry.get("placeholder", False)
    if not isinstance(placeholder, bool):
        raise bad(f"placeholder is true or false, not {placeholder!r}")
    if NOT_FOR_MINORS.search(f"{title}\n{description}"):
        raise bad("minors use GLOW: no alcohol, age-restricted areas, gambling or cash (CLAUDE.md §12)")
    return Perk(perk_id, festival, kind, effect, title, description, rule, placeholder)


def _text(entry: dict, name: str, limit: int, bad: Callable[[str], CatalogueError]) -> str:
    """A required text field: 1 to `limit` characters once trimmed."""
    value = entry.get(name)
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise bad(f"{name} needs 1 to {limit} characters of text, not {value!r}")
    return value.strip()


def _rule(raw: object, bad: Callable[[str], CatalogueError]) -> Rule:
    """A catalogue rule ({"type": "nights", "nights": 3}) as a Rule: a known type, and its number if it needs one."""
    rule_type = raw.get("type") if isinstance(raw, dict) else None
    if not isinstance(rule_type, str) or rule_type not in RULE_PARAMS:
        raise bad(f"the rule needs a type, one of {', '.join(RULE_PARAMS)}; not {raw!r}")
    param = RULE_PARAMS[rule_type]
    unknown = sorted(set(raw) - {"type", param})
    if unknown:
        takes = f"only '{param}'" if param else "no parameter"
        raise bad(f"the {rule_type} rule takes {takes}, not {', '.join(map(repr, unknown))}")
    if param is None:
        return Rule(rule_type)
    value = raw.get(param)
    if type(value) is not int or value < 1:     # type(): true/false are not numbers here
        raise bad(f"the {rule_type} rule needs '{param}', a whole number of at least 1, not {value!r}")
    return Rule(rule_type, value)


# --- what GLOW knows about one fan at one festival ------------------------------------------------------------------

PostId = int | str      # clip_posts.id (BE-06)


@dataclass(frozen=True)
class Post:
    """One TikTok post the fan linked, and its latest stats snapshot."""
    id: PostId
    clip_id: str | None              # the GLOW clip it shows; None for a post made without GLOW (BE-16): never counts
    checked: bool = False            # BE-06 found the video on its TikTok page (clip_posts.checked)
    verified: bool = False           # it is on the fan's connected TikTok account (BE-08)
    views: int | None = None         # its latest snapshot's views; None before the first snapshot
    stats_source: str | None = None  # where that snapshot comes from: "tiktok" or "simulated" (glow/stats.py)

    def __post_init__(self) -> None:
        if self.views is not None and (type(self.views) is not int or self.views < 0):
            raise ValueError(f"views must be a whole number of at least 0 or None, not {self.views!r}")

    @property
    def with_glow(self) -> bool:
        """The post shows a GLOW clip. Posts made without GLOW are for analysis only (Q15)."""
        return self.clip_id is not None

    @property
    def counts(self) -> bool:
        """The post can unlock perks: it shows a GLOW clip, and GLOW confirmed it (checked or verified)."""
        return self.with_glow and (self.checked or self.verified)

    @property
    def trusted_views(self) -> bool:
        """Its views are TikTok's own numbers for a post verified on the fan's account."""
        return self.verified and self.stats_source == TRUSTED_STATS


@dataclass(frozen=True)
class Edit:
    """One of the fan's finished GLOW edits at this festival."""
    clip_id: str
    night: str | None    # the night it was filmed (two stages on the same night are one night); None if not known


@dataclass(frozen=True)
class Facts:
    """What GLOW knows about one fan at one festival. Only this festival's clips and posts belong here (US-07)."""
    festival: str
    posts: tuple[Post, ...] = ()        # the fan's linked posts, first linked first, with and without GLOW
    picks: tuple[str, ...] = ()         # their clips a staff member approved for repost (BE-15), first approved first
    crew_edits: tuple[str, ...] = ()    # the finished combined edits of their crews (BE-13), oldest first
    edits: tuple[Edit, ...] = ()        # their finished GLOW edits, first finished first

    def counted_posts(self) -> list[Post]:
        """The posts that can unlock perks (Post.counts), first linked first."""
        return [post for post in self.posts if post.counts]

    def nights(self) -> list[str]:
        """The different nights the fan has a finished GLOW edit from, in the order they were reached."""
        return list(dict.fromkeys(edit.night for edit in self.edits if edit.night is not None))


# --- the five rules -------------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Hit:
    """A rule that is met: the clip and post that met it, and whether GLOW can trust what met it."""
    clip_id: str | None = None
    post_id: PostId | None = None
    trusted: bool = True


def first_post(rule: Rule, facts: Facts) -> Hit | None:
    """The fan's first linked post of a GLOW clip that GLOW confirmed (checked or verified)."""
    posts = facts.counted_posts()
    return Hit(posts[0].clip_id, posts[0].id) if posts else None


def staff_pick(rule: Rule, facts: Facts) -> Hit | None:
    """The first of the fan's clips a staff member approved for repost."""
    return Hit(facts.picks[0]) if facts.picks else None


def crew_edit(rule: Rule, facts: Facts) -> Hit | None:
    """The first combined edit one of the fan's crews finished."""
    return Hit(facts.crew_edits[0]) if facts.crew_edits else None


def nights(rule: Rule, facts: Facts) -> Hit | None:
    """GLOW edits from `rule.target` different nights: the edit that reached the last of them unlocks it."""
    reached: set[str] = set()
    for edit in facts.edits:
        if edit.night is not None and edit.night not in reached:
            reached.add(edit.night)
            if len(reached) == rule.target:
                return Hit(edit.clip_id)
    return None


def views_at_least(rule: Rule, facts: Facts) -> Hit | None:
    """A confirmed GLOW post whose latest snapshot has at least `rule.target` views. Trusted only on TikTok's own
    numbers for a verified post, otherwise the unlock is DEMO; a trusted post that qualifies wins over an earlier
    untrusted one."""
    reached = [post for post in facts.counted_posts() if post.views is not None and post.views >= rule.target]
    if not reached:
        return None
    post = next((post for post in reached if post.trusted_views), reached[0])
    return Hit(post.clip_id, post.id, trusted=post.trusted_views)


RULES: dict[str, Callable[[Rule, Facts], Hit | None]] = {
    "first_post": first_post,
    "staff_pick": staff_pick,
    "crew_edit": crew_edit,
    "nights": nights,
    "views_at_least": views_at_least,
}


# --- unlocks and progress -------------------------------------------------------------------------------------------

@dataclass(frozen=True)
class Unlock:
    """A perk the fan has earned, as phase 2 stores it in user_perks (the code is drawn then, with code_for)."""
    perk_id: str
    clip_id: str | None        # the clip that unlocked it ("from_clip_id")
    post_id: PostId | None     # the post that unlocked it (first_post, views_at_least)
    demo: bool                 # a placeholder perk, or views GLOW cannot trust: shown as DEMO, never redeemed


def _own(perk: Perk, facts: Facts) -> Facts:
    """The facts if they are about the perk's festival; no facts at all otherwise (other festivals never count)."""
    return facts if facts.festival == perk.festival else Facts(perk.festival)


def check(perk: Perk, facts: Facts) -> Unlock | None:
    """The fan's unlock of this perk, or None while it is locked."""
    hit = RULES[perk.rule.type](perk.rule, _own(perk, facts))
    if hit is None:
        return None
    return Unlock(perk.id, hit.clip_id, hit.post_id, demo=perk.placeholder or not hit.trusted)


def newly_unlocked(facts: Facts, perks: Iterable[Perk] | None = None, already: Iterable[str] = ()) -> list[Unlock]:
    """The perks of the fan's festival they earn now and do not have yet, in catalogue order.

    `already` holds the ids of the perks they have. Those are skipped whatever the facts say now, so a perk never
    unlocks twice, and nothing here ever takes a perk back (a staff pick later rejected keeps its perk)."""
    have = set(already)
    unlocks = []
    for perk in for_festival(facts.festival, perks):
        unlock = None if perk.id in have else check(perk, facts)
        if unlock:
            unlocks.append(unlock)
    return unlocks


def progress(perk: Perk, facts: Facts) -> dict | None:
    """How far the fan is towards a locked perk: {"current": 2, "target": 3, "unit": "nights"}, or views. None for the
    rules met in one step (first post, staff pick, crew edit). Views: the best of the posts that count."""
    facts = _own(perk, facts)
    if perk.rule.type == "nights":
        current = len(facts.nights())
    elif perk.rule.type == "views_at_least":
        current = max((post.views for post in facts.counted_posts() if post.views is not None), default=0)
    else:
        return None
    return {"current": min(current, perk.rule.target), "target": perk.rule.target, "unit": UNITS[perk.rule.type]}


# --- festival codes -------------------------------------------------------------------------------------------------

def new_code() -> str:
    """A festival perk's code, as stored: 8 random characters without look-alikes ("K7Q29MZD"). `secrets`, so it
    cannot be guessed: 31^8 is about 850 billion codes, and staff may check at most 30 a minute (BE-19)."""
    return "".join(secrets.choice(CODE_ALPHABET) for _ in range(CODE_LENGTH))


def code_for(perk: Perk) -> str | None:
    """A new code for a festival perk; None for a digital perk, which GLOW applies itself."""
    return new_code() if perk.kind == "festival" else None


# --- the priority lane's fairness rule ------------------------------------------------------------------------------

PRIORITY, NORMAL = "priority", "normal"
Job = TypeVar("Job")


def next_job(priority: Sequence[Job], normal: Sequence[Job], last_lane: str | None = None) -> tuple[Job, str] | None:
    """The job the worker starts next and its lane, from the two queues (oldest job first in each); None if both are
    empty. `last_lane` is the lane of the job it started last.

    Priority jobs (fans with the priority lane) go first, but never two in a row while a normal job waits, so at least
    every second job started is a normal one and no fan waits forever. With no normal job waiting, priority jobs run
    one after another."""
    if priority and not (normal and last_lane == PRIORITY):
        return priority[0], PRIORITY
    if normal:
        return normal[0], NORMAL
    return None
