"""Versioned terms (BE-20): the texts every fan accepts at sign-up, and again when they change (US-17, CLAUDE.md §12).

One Markdown file per version in data/terms/, named after the day it was published (`2026-12-12.md`); the newest is
the current version. Each file opens with simple `key: value` lines between two `---` lines, then the full text:

    ---
    title: Termenii și condițiile GLOW
    summary: Orice clip făcut de GLOW poate fi folosit de festival (repostat, cu creditare)
    usage_clause: true
    draft: true
    ---
    <the full text, in Markdown>

- `summary`: the plain line shown next to the "Accept termenii" checkbox.
- `usage_clause: true`: this version lets the festival use any video GLOW makes (team decision Q10). Only clips of fans
  who accepted such a version are assigned to staff (BE-15).
- `draft: true`: a placeholder until the festival's legal text arrives (Q19); the app shows it as a draft.

Files only: no database and no HTTP here. Every file is checked when the texts are first read, and a broken one raises
TermsError naming the file, so GLOW never starts with broken terms.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TERMS_DIR = ROOT / "data" / "terms"     # tests point this at a temporary folder

FENCE = "---"
TEXT_FIELDS = ("title", "summary")
BOOL_FIELDS = ("usage_clause", "draft")
VERSION_FILE = re.compile(r"\d{4}-\d{2}-\d{2}\.md")


class TermsError(ValueError):
    """A terms file (or folder) GLOW refuses to load. The message starts with its path."""


@dataclass(frozen=True)
class Terms:
    """One version of the terms."""
    version: str          # "2026-12-12": the file name without .md
    title: str
    summary: str          # the plain one-line summary shown at sign-up
    usage_clause: bool    # the festival may use any video GLOW makes
    draft: bool           # a placeholder, not the festival's legal text yet
    text_md: str          # the full text (Markdown), without the front matter


def all_terms() -> tuple[Terms, ...]:
    """Every version in TERMS_DIR, oldest first. Read once; clear_cache() reads the folder again."""
    return _load(TERMS_DIR)


def current() -> Terms:
    """The version every fan must have accepted: the newest one."""
    return all_terms()[-1]


def get(version: object) -> Terms | None:
    """The terms of `version` ("2026-12-12"), or None if GLOW has no such version."""
    return next((terms for terms in all_terms() if terms.version == version), None)


def version_has_usage_clause(version: object) -> bool:
    """True if `version` exists and lets the festival use any GLOW video. An unknown version grants nothing."""
    terms = get(version)
    return terms is not None and terms.usage_clause


def public(terms: Terms) -> dict:
    """The body of `GET /api/terms`."""
    return {"version": terms.version, "title": terms.title, "summary": terms.summary,
            "text_md": terms.text_md, "draft": terms.draft}


def clear_cache() -> None:
    """Forget the texts read so far, so the next call reads TERMS_DIR again (tests)."""
    _load.cache_clear()


# --- reading the files ---------------------------------------------------------------------------------------------

@lru_cache(maxsize=1)
def _load(folder: Path) -> tuple[Terms, ...]:
    """Read and check every version in `folder`. Hidden files (.DS_Store, .gitkeep) are skipped; anything else must be
    a version file."""
    if not folder.is_dir():
        raise TermsError(f"{folder}: the terms folder does not exist")
    versions = [_read(path) for path in folder.iterdir() if not path.name.startswith(".")]
    if not versions:
        raise TermsError(f"{folder}: no terms; add the first version as YYYY-MM-DD.md")
    return tuple(sorted(versions, key=lambda terms: terms.version))


def _read(path: Path) -> Terms:
    """One version file -> Terms, or TermsError naming the file."""
    def problem(text: str) -> TermsError:
        return TermsError(f"{path}: {text}")

    if not path.is_file() or not VERSION_FILE.fullmatch(path.name):
        raise problem("not a terms version; name it after the day it is published, YYYY-MM-DD.md")
    version = path.name.removesuffix(".md")
    try:
        date.fromisoformat(version)
    except ValueError:
        raise problem(f"{version} is not a real day") from None
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        raise problem("not UTF-8 text") from None

    if not lines or lines[0].strip() != FENCE:
        raise problem("must start with a front matter block: a '---' line, the fields, another '---' line")
    end = next((i for i, line in enumerate(lines) if i > 0 and line.strip() == FENCE), None)
    if end is None:
        raise problem("the front matter has no closing '---' line")

    fields: dict[str, str] = {}
    for line in lines[1:end]:
        if not line.strip():
            continue
        key, colon, value = line.partition(":")
        key = key.strip()
        if not colon or not key:
            raise problem(f"front matter line {line.strip()!r} is not 'key: value'")
        if key not in TEXT_FIELDS + BOOL_FIELDS:
            raise problem(f"unknown front matter field {key!r}")
        if key in fields:
            raise problem(f"front matter field {key!r} is given twice")
        fields[key] = value.strip()

    for key in TEXT_FIELDS + BOOL_FIELDS:
        if key not in fields:
            raise problem(f"missing front matter field {key!r}")
    for key in TEXT_FIELDS:
        if not fields[key]:
            raise problem(f"front matter field {key!r} is empty")
    for key in BOOL_FIELDS:
        if fields[key] not in ("true", "false"):
            raise problem(f"front matter field {key!r} must be true or false, not {fields[key]!r}")

    text_md = "\n".join(lines[end + 1:]).strip()
    if not text_md:
        raise problem("no text after the front matter")
    return Terms(version=version, title=fields["title"], summary=fields["summary"],
                 usage_clause=fields["usage_clause"] == "true", draft=fields["draft"] == "true", text_md=text_md)
