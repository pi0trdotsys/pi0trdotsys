"""Tests for scripts/build_art.py: pure SVG generation, no network."""

import sys
from datetime import date
from pathlib import Path
from xml.dom import minidom

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_art as a  # noqa: E402

REL = {"tag": "v1.2", "published": "2026-12-07"}


def parses(svg: str):
    return minidom.parseString(svg.encode())


def test_wrap_breaks_on_words_and_ends_with_an_ellipsis_when_too_long():
    assert a.wrap("one two three", 7, 5) == ["one two", "three"]
    lines = a.wrap("alpha beta gamma delta epsilon zeta", 10, 2)
    assert len(lines) == 2 and lines[-1].endswith("…") and all(len(x) <= 10 for x in lines)


def test_plain_drops_markdown():
    assert a.plain("*Kropi* - see [docs](https://x.y) now") == "Kropi - see docs now"


@pytest.mark.parametrize("thumb", [None, ("data:image/jpeg;base64,AAAA", "portrait"), ("data:image/jpeg;base64,AAAA", "wide")])
def test_card_is_valid_svg_for_every_layout(thumb):
    svg = a.card_svg('Fish & "Chips"', "A long description " * 12, "Kotlin · <Web>", REL, "2026-12-09T10:00:00Z", thumb, "updated", "no release")
    parses(svg)
    assert "v1.2" in svg and "updated 2026-12-09" in svg and ("data:image/jpeg" in svg) == bool(thumb)


@pytest.mark.parametrize("thumb", [None, ("data:image/jpeg;base64,AAAA", "portrait"), ("data:image/jpeg;base64,AAAA", "wide")])
def test_spotlight_is_valid_svg_for_every_layout(thumb):
    svg = a.spotlight_svg("Cyborg & Board", "A long description " * 20, "Kotlin", REL, "2026-12-09T10:00:00Z", thumb, "updated", "no release", "APK")
    parses(svg)
    assert "APK" in svg and "v1.2" in svg


def test_card_shows_the_download_pill_and_keeps_a_margin():
    svg = a.card_svg("X", "t", "K", REL, None, None, "updated", "no release", "APK")
    assert ">APK<" in svg and f'width="{a.CARD_W + 16}"' in svg


def test_card_without_release_says_so():
    svg = a.card_svg("X", "text", "Py", None, "2026-12-09T10:00:00Z", None, "akt.", "brak wydania")
    assert "brak wydania · akt. 2026-12-09" in svg


def test_thumbnail_crops_to_the_box_and_picks_the_layout():
    pil = pytest.importorskip("PIL.Image")
    import io

    def png(w, h):
        buf = io.BytesIO()
        pil.new("RGB", (w, h), (200, 100, 0)).save(buf, "PNG")
        return buf.getvalue()

    uri, kind = a.thumbnail(png(300, 800))
    assert kind == "portrait" and uri.startswith("data:image/jpeg;base64,")
    assert a.thumbnail(png(1600, 800))[1] == "wide"
    assert a.thumbnail(b"not an image") is None


def test_relative_days():
    today = date(2026, 12, 10)
    assert a.relative_days("2026-12-10T08:00:00Z", today) == "today"
    assert a.relative_days("2026-12-09T08:00:00Z", today) == "yesterday"
    assert a.relative_days("2026-12-05T08:00:00Z", today) == "5 days ago"


@pytest.mark.parametrize("kind", ["wide", "compact"])
def test_terminal_facts_carry_live_values_and_fit(kind):
    facts = a.terminal_facts(kind, repos=52, released=25, latest="pioogle-discover v0.18.0-beta", last_push="today")
    assert "52 public" in facts and "pioogle-discover" in facts and "last push today" in facts
    assert facts.count("<g class=\"fd\"") == 7
    parses(f"<svg xmlns='http://www.w3.org/2000/svg'>{facts}</svg>")


def test_terminal_template_needs_its_marker():
    with pytest.raises(ValueError):
        a.fill_terminal("<svg/>", "wide", repos=1, released=1, latest="x", last_push="today")


def test_tagline_has_a_timeline_per_role_and_a_reduced_motion_fallback():
    svg = a.tagline_svg(["Kotlin dev", "Linux tinkerer"])
    parses(svg)
    assert "Kotlin dev" in svg and "Linux tinkerer" in svg and "@keyframes v1" in svg and "prefers-reduced-motion" in svg


def test_weekly_counts_bucket_by_week_and_ignore_old_dates():
    today = date(2026, 12, 10)
    counts = a.weekly_counts(["2026-12-10T01:00:00Z", "2026-12-04", "2026-12-03", "2025-01-01"], today, weeks=4)
    assert counts == [0, 0, 1, 2]  # ages 0 and 6 fall in the last week, age 7 in the one before; the 2025 date is dropped


def test_activity_chart_is_valid_and_survives_an_empty_year():
    today = date(2026, 12, 10)
    parses(a.activity_svg(["2026-12-09", "2026-12-01"], ["2026-12-01"], today, "Title", "commits", "releases"))
    parses(a.activity_svg([], [], today, "Title", "commits", "releases"))
