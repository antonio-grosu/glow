"""Versioned terms of glow/terms.py (BE-20): the texts in data/terms/ and their loader. Pure unit tests: no database,
no HTTP."""
import json
import logging

import pytest

from glow import terms

SUMMARY = "Orice clip făcut de GLOW poate fi folosit de festival (repostat, cu creditare)"
GOOD_FRONT = {"title": "Termenii GLOW", "summary": SUMMARY, "usage_clause": "true", "draft": "false"}
CEDILLA = "şţŞŢ"          # wrong Romanian letters (s, t with a cedilla)
COMMA_BELOW = "șțȘȚ"      # the right ones


@pytest.fixture
def folder(tmp_path, monkeypatch):
    """An empty terms folder in place of data/terms/, for this test only."""
    path = tmp_path / "terms"
    path.mkdir()
    monkeypatch.setattr(terms, "TERMS_DIR", path)
    terms.clear_cache()
    yield path
    terms.clear_cache()


def write(folder, name, body="Textul termenilor.", **front):
    """Write a version file with a valid front matter, changed by `front` (a value of None leaves the field out)."""
    fields = {**GOOD_FRONT, **front}
    lines = "".join(f"{key}: {value}\n" for key, value in fields.items() if value is not None)
    path = folder / name
    path.write_text(f"---\n{lines}---\n\n{body}\n", encoding="utf-8")
    return path


# --- the real texts in data/terms/ ---------------------------------------------------------------------------------

def test_first_version_is_a_draft_with_the_usage_clause():
    first = terms.get("2026-12-12")
    assert first is not None
    assert (first.version, first.draft, first.usage_clause) == ("2026-12-12", True, True)
    assert first.summary == SUMMARY                      # US-17 AC1, word for word
    assert first.title == "Termenii și condițiile GLOW"
    opening = first.text_md.splitlines()[0]              # the draft warning is the first thing a fan reads
    assert "CIORNĂ" in opening and "nu este textul juridic final" in opening
    assert not first.text_md.startswith(terms.FENCE) and "usage_clause" not in first.text_md


def test_every_real_version_loads_and_the_current_one_is_among_them():
    versions = terms.all_terms()
    assert versions and terms.current() == versions[-1]
    assert [t.version for t in versions] == sorted(t.version for t in versions)


def test_real_texts_use_comma_below_s_and_t():
    files = sorted(terms.TERMS_DIR.glob("*.md"))
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8")
        assert not any(c in text for c in CEDILLA), f"{path.name}: ş/ţ with a cedilla; use ș/ț (comma below)"
        assert any(c in text for c in COMMA_BELOW), f"{path.name}: no ș/ț at all; is the text Romanian?"


# --- picking a version ---------------------------------------------------------------------------------------------

def test_current_is_the_newest_of_several_versions(folder):
    for version in ("2026-12-31", "2027-01-05", "2026-12-12"):
        write(folder, f"{version}.md", title=f"Termeni {version}")
    assert [t.version for t in terms.all_terms()] == ["2026-12-12", "2026-12-31", "2027-01-05"]
    assert terms.current().version == "2027-01-05"
    assert terms.current().title == "Termeni 2027-01-05"


@pytest.mark.parametrize("version", ["2025-01-01", "", "2026-12-12.md", None, 20261212, ["2026-12-12"]])
def test_unknown_version_is_none(folder, version):
    write(folder, "2026-12-12.md")
    assert terms.get(version) is None
    assert terms.version_has_usage_clause(version) is False


def test_version_has_usage_clause_both_ways(folder):
    write(folder, "2026-12-12.md", usage_clause="true")
    write(folder, "2027-01-05.md", usage_clause="false")
    assert terms.version_has_usage_clause("2026-12-12") is True
    assert terms.version_has_usage_clause("2027-01-05") is False


def test_public_is_exactly_the_api_contract(folder):
    write(folder, "2026-12-12.md", body="## Titlu\n\nTextul complet.", draft="true")
    body = terms.public(terms.current())
    assert body == {"version": "2026-12-12", "title": "Termenii GLOW", "summary": SUMMARY,
                    "text_md": "## Titlu\n\nTextul complet.", "draft": True}
    assert json.loads(json.dumps(body, ensure_ascii=False)) == body


def test_texts_are_read_once_until_the_cache_is_cleared(folder):
    write(folder, "2026-12-12.md")
    assert terms.current().version == "2026-12-12"
    write(folder, "2027-01-05.md")
    assert terms.current().version == "2026-12-12"       # cached
    terms.clear_cache()
    assert terms.current().version == "2027-01-05"


# --- the file format -----------------------------------------------------------------------------------------------

def test_front_matter_details(folder):
    """Windows line ends, blank lines and spaces in the front matter, a colon in a value, a '---' rule in the text."""
    raw = ("---\r\n\r\ntitle:   Termeni: versiunea 2  \r\nsummary: Rezumat\r\nusage_clause: false\r\ndraft: true\r\n"
           "---  \r\n\r\nPrima parte.\r\n\r\n---\r\n\r\nA doua parte.\r\n\r\n")
    (folder / "2026-12-12.md").write_bytes(raw.encode("utf-8"))
    loaded = terms.current()
    assert (loaded.title, loaded.summary, loaded.usage_clause, loaded.draft) == (
        "Termeni: versiunea 2", "Rezumat", False, True)
    assert loaded.text_md == "Prima parte.\n\n---\n\nA doua parte."


def test_missing_or_empty_folder_raises(folder, monkeypatch):
    with pytest.raises(terms.TermsError, match="no terms"):
        terms.all_terms()
    monkeypatch.setattr(terms, "TERMS_DIR", folder / "nowhere")
    with pytest.raises(terms.TermsError, match="does not exist"):
        terms.current()


STRAY_NAMES = ["README.md", "2026-12-12.md~", "#2026-12-12.md#", "2026-12-12.md.bak", "Thumbs.db", ".DS_Store",
               "._2026-12-12.md", "terms.md", "2026-12-1.md", "2026-12-12.txt", "2026-12-12.MD", "drafts"]


@pytest.mark.parametrize("name", STRAY_NAMES)
def test_files_not_named_like_a_version_are_skipped_with_a_warning(folder, name, caplog):
    write(folder, "2027-01-05.md")
    if name == "drafts":
        (folder / name).mkdir()
    else:
        (folder / name).write_bytes(b"\x00\x05 not a version")
    with caplog.at_level(logging.WARNING, logger=terms.logger.name):
        assert [t.version for t in terms.all_terms()] == ["2027-01-05"]
    assert f"skipped {folder / name}" in caplog.text


def test_only_stray_files_is_no_terms(folder):
    (folder / "README.md").write_text("how to publish")
    with pytest.raises(terms.TermsError, match="no terms"):
        terms.all_terms()


def test_byte_order_mark_and_quotes_are_accepted(folder):
    """A file saved with a UTF-8 BOM (some Windows editors), and values in quotes as YAML writes them."""
    path = write(folder, "2027-01-05.md", title='"Termenii GLOW"', summary="'Rezumat: scurt'", usage_clause='"true"')
    path.write_bytes("\ufeff".encode("utf-8") + path.read_bytes())
    loaded = terms.current()
    assert (loaded.title, loaded.summary, loaded.usage_clause) == ("Termenii GLOW", "Rezumat: scurt", True)


@pytest.mark.parametrize("raw, value", [('"Termeni\'', '"Termeni\''), ('"Termeni" GLOW', '"Termeni" GLOW'),
                                        ("O'Brien", "O'Brien"), ('" Termeni "', "Termeni")])
def test_only_matching_quotes_around_the_whole_value_are_removed(folder, raw, value):
    write(folder, "2027-01-05.md", title=raw)
    assert terms.current().title == value


def test_empty_quoted_value_is_empty(folder):
    write(folder, "2027-01-05.md", title='""')
    with pytest.raises(terms.TermsError, match="'title' is empty"):
        terms.all_terms()


def test_impossible_day_raises(folder):
    write(folder, "2026-02-30.md")
    with pytest.raises(terms.TermsError, match="not a real day") as err:
        terms.all_terms()
    assert "2026-02-30.md" in str(err.value)


def test_folder_named_like_a_version_raises(folder):
    (folder / "2026-12-12.md").mkdir()
    with pytest.raises(terms.TermsError, match="a folder, not a terms version file") as err:
        terms.all_terms()
    assert "2026-12-12.md" in str(err.value)


@pytest.mark.parametrize("field", ["title", "summary", "usage_clause", "draft"])
def test_missing_field_raises(folder, field):
    write(folder, "2026-12-12.md", **{field: None})
    with pytest.raises(terms.TermsError, match=f"missing front matter field '{field}'") as err:
        terms.all_terms()
    assert "2026-12-12.md" in str(err.value)


@pytest.mark.parametrize("field", ["usage_clause", "draft"])
@pytest.mark.parametrize("value", ["yes", "True", "TRUE", "1", "", "true # da"])
def test_non_boolean_flag_raises(folder, field, value):
    write(folder, "2026-12-12.md", **{field: value})
    with pytest.raises(terms.TermsError, match=f"'{field}' must be true or false") as err:
        terms.all_terms()
    assert "2026-12-12.md" in str(err.value)


@pytest.mark.parametrize("field", ["title", "summary"])
def test_empty_text_field_raises(folder, field):
    write(folder, "2026-12-12.md", **{field: "  "})
    with pytest.raises(terms.TermsError, match=f"'{field}' is empty") as err:
        terms.all_terms()
    assert "2026-12-12.md" in str(err.value)


BAD_CONTENTS = {
    "no front matter": ("Textul termenilor.\n", "must start with a front matter"),
    "empty file": ("", "must start with a front matter"),
    "front matter not closed": ("---\ntitle: T\nsummary: S\nusage_clause: true\ndraft: true\n\nText.\n",
                                "no closing '---'"),
    "line without a colon": ("---\ntitle T\nsummary: S\nusage_clause: true\ndraft: true\n---\nText.\n",
                             "is not 'key: value'"),
    "line without a key": ("---\n: T\nsummary: S\nusage_clause: true\ndraft: true\n---\nText.\n",
                           "is not 'key: value'"),
    "unknown field": ("---\ntitle: T\nsummary: S\nusage_clase: true\nusage_clause: true\ndraft: true\n---\nText.\n",
                      "unknown front matter field 'usage_clase'"),
    "field given twice": ("---\ntitle: T\nsummary: S\nusage_clause: true\nusage_clause: false\ndraft: true\n---\nT.\n",
                          "'usage_clause' is given twice"),
    "no text": ("---\ntitle: T\nsummary: S\nusage_clause: true\ndraft: true\n---\n\n  \n", "no text after"),
}


@pytest.mark.parametrize("case", BAD_CONTENTS)
def test_bad_content_raises(folder, case):
    content, message = BAD_CONTENTS[case]
    write(folder, "2026-12-12.md")
    (folder / "2027-01-05.md").write_text(content, encoding="utf-8")
    with pytest.raises(terms.TermsError, match=message) as err:
        terms.all_terms()
    assert "2027-01-05.md" in str(err.value)


def test_text_that_is_not_utf8_raises(folder):
    (folder / "2026-12-12.md").write_bytes("---\ntitle: Termeni și condiții\n".encode("utf-16"))
    with pytest.raises(terms.TermsError, match="not UTF-8") as err:
        terms.all_terms()
    assert "2026-12-12.md" in str(err.value)


def test_a_broken_file_stops_every_lookup_until_fixed(folder):
    write(folder, "2026-12-12.md", draft="maybe")
    for lookup in (terms.all_terms, terms.current, lambda: terms.get("2026-12-12"),
                   lambda: terms.version_has_usage_clause("2026-12-12")):
        with pytest.raises(terms.TermsError):
            lookup()
    write(folder, "2026-12-12.md", draft="true")              # nothing broken is cached: no clear_cache() needed
    assert terms.current().draft is True
