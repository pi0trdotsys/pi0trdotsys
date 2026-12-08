"""Tests for scripts/build_readme.py: rendering and partitioning only, no network."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_readme as b  # noqa: E402

CONFIG = {
    "owner": "me",
    "profile_repo": "me",
    "exclude": ["Hidden"],
    "uncategorised_title": "New",
    "featured": [
        {"repo": "Alpha", "name": "Alpha App", "text": "does a thing", "stack": "Kotlin"},
        {"repo": "Gone", "name": "Gone", "text": "deleted", "stack": "-"},
    ],
    "groups": [
        {"title": "Tools", "items": ["Beta", {"repo": "Gamma", "label": "Gamma Pro", "note": "local"}, "Missing"]},
        {"title": "Empty", "items": ["Missing"]},
    ],
}


def repo(name, **kw):
    return {"name": name, "fork": False, "archived": False, "private": False, **kw}


REPOS = [repo("Alpha"), repo("Beta"), repo("Gamma"), repo("Delta"), repo("Hidden"), repo("me"), repo("Forked", fork=True), repo("Old", archived=True), repo("Secret", private=True)]
TEMPLATE = "intro\n<!-- FEATURED:START -->\nold\n<!-- FEATURED:END -->\nmid\n<!-- MORE:START -->\nold\n<!-- MORE:END -->\noutro\n"


def test_listed_filters_forks_archived_private_excluded_and_profile():
    exclude = {"hidden", "me"}
    names = [r["name"] for r in REPOS if b.is_listed(r, exclude)]
    assert names == ["Alpha", "Beta", "Gamma", "Delta"]


def test_ci_badge_links_to_the_workflow():
    badge = b.ci_badge("me", "Alpha", "ci.yml")
    assert badge.startswith("[![CI](https://github.com/me/Alpha/actions/workflows/ci.yml/badge.svg")
    assert badge.endswith("(https://github.com/me/Alpha/actions/workflows/ci.yml)")
    assert b.ci_badge("me", "Alpha", None) == "-"


def test_featured_table_skips_missing_repos(capsys):
    table = b.render_featured(CONFIG, {"alpha", "beta"}, {"Alpha": "ci.yml"})
    lines = table.split("\n")
    assert lines[0] == "| Project | What it is | Stack | CI |"
    assert len(lines) == 3  # header, separator, Alpha only
    assert "[**Alpha App**](https://github.com/me/Alpha) | does a thing | Kotlin |" in lines[2]
    assert "Gone" in capsys.readouterr().err


def test_groups_render_labels_notes_and_drop_missing(capsys):
    listed = [r for r in REPOS if b.is_listed(r, {"hidden", "me"})]
    text = b.render_groups(CONFIG, {"alpha", "beta", "gamma", "delta"}, listed)
    lines = text.split("\n")
    assert lines[0] == "- **Tools** - [Beta](https://github.com/me/Beta) · [Gamma Pro](https://github.com/me/Gamma) (local)"
    assert not any("Empty" in line for line in lines)  # group with only missing repos disappears
    assert "Missing" in capsys.readouterr().err


def test_new_repos_land_in_the_uncategorised_group():
    listed = [r for r in REPOS if b.is_listed(r, {"hidden", "me"})]
    text = b.render_groups(CONFIG, {"alpha", "beta", "gamma", "delta"}, listed)
    assert text.split("\n")[-1] == "- **New** - [Delta](https://github.com/me/Delta)"


def test_featured_repo_is_not_repeated_in_groups():
    listed = [r for r in REPOS if b.is_listed(r, {"hidden", "me"})]
    text = b.render_groups(CONFIG, {"alpha", "beta", "gamma", "delta"}, listed)
    assert "Alpha" not in text


def test_build_fills_both_blocks_and_keeps_the_rest():
    out = b.build(CONFIG, TEMPLATE, REPOS, {"Alpha": "ci.yml"})
    assert out.startswith("intro\n<!-- FEATURED:START -->\n| Project |")
    assert "old" not in out
    assert out.endswith("<!-- MORE:END -->\noutro\n")
    assert "\nmid\n" in out


def test_build_is_idempotent():
    once = b.build(CONFIG, TEMPLATE, REPOS, {"Alpha": "ci.yml"})
    assert b.build(CONFIG, once, REPOS, {"Alpha": "ci.yml"}) == once


def test_missing_marker_is_an_error():
    with pytest.raises(ValueError, match="FEATURED"):
        b.fill_block("no markers here", "FEATURED", "x")


def wf(path, name, state="active"):
    return {"path": path, "name": name, "state": state}


def test_pick_prefers_an_explicit_ci_workflow():
    flows = [wf(".github/workflows/tests.yml", "Tests"), wf(".github/workflows/ci.yml", "CI")]
    assert b.pick_ci_workflow(flows) == "ci.yml"


def test_pick_falls_back_to_a_test_or_build_workflow():
    flows = [wf(".github/workflows/dependabot-automerge.yml", "Dependabot auto-merge"), wf(".github/workflows/tests.yml", "Tests")]
    assert b.pick_ci_workflow(flows) == "tests.yml"
    assert b.pick_ci_workflow([wf(".github/workflows/android.yml", "FlorisBoard CI")]) == "android.yml"


def test_pick_never_returns_an_unrelated_workflow():
    flows = [wf("dynamic/pages/pages-build-deployment", "pages-build-deployment"), wf(".github/workflows/release.yml", "Release"), wf(".github/workflows/dependabot-automerge.yml", "Dependabot auto-merge")]
    assert b.pick_ci_workflow(flows) is None
    assert b.pick_ci_workflow([wf(".github/workflows/ci.yml", "CI", state="disabled_manually")]) is None