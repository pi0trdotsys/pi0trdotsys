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


REL = {"tag": "v1.2", "url": "https://github.com/me/Alpha/releases/tag/v1.2", "published": "2026-05-01",
       "assets": [{"name": "app-debug.apk", "url": "https://x/debug.apk"}, {"name": "app-release.apk", "url": "https://x/release.apk"}]}


def make_data(**kw):
    base = dict(repos=REPOS, workflows={"Alpha": "ci.yml"}, releases={"Alpha": REL, "Beta": {**REL, "tag": "v9", "published": "2026-06-01", "assets": []}},
                languages={"Alpha": {"Kotlin": 750, "Python": 250}, "Beta": {"Kotlin": 250, "Shell": 250}}, images={("Alpha", "a.png")})
    base.update(kw)
    return b.Data(**base)


def test_featured_table_skips_missing_repos(capsys):
    lines = b.render_featured(CONFIG, "en", make_data()).split("\n")
    assert lines[0] == "| Project | What it is | Stack | Latest | CI | Scorecard |"
    assert len(lines) == 3  # header, separator, Alpha only
    assert "[**Alpha App**](https://github.com/me/Alpha) | does a thing | Kotlin |" in lines[2]
    assert "Gone" in capsys.readouterr().err


def test_featured_uses_polish_text_and_labels():
    config = {**CONFIG, "featured": [{**CONFIG["featured"][0], "text_pl": "robi rzecz"}]}
    lines = b.render_featured(config, "pl", make_data()).split("\n")
    assert lines[0].startswith("| Projekt | Co to jest |")
    assert "robi rzecz" in lines[2]


def test_latest_cell_links_release_and_prefers_the_release_apk():
    cell = b.latest_cell({}, REL)
    assert cell == "[v1.2](https://github.com/me/Alpha/releases/tag/v1.2) · [APK](https://x/release.apk)"
    assert b.latest_cell({}, None) == "-"
    assert b.latest_cell({}, None, "2026-12-05T10:00:00Z") == "updated 2026-12-05"
    assert b.latest_cell({}, None, "2026-12-05T10:00:00Z", "pl") == "akt. 2026-12-05"
    assert b.latest_cell({}, {**REL, "assets": []}).endswith("(https://github.com/me/Alpha/releases/tag/v1.2)")


def test_pick_asset_honours_an_override_and_falls_back_to_zip():
    assert b.pick_asset(REL["assets"], "debug")["url"] == "https://x/debug.apk"
    assert b.pick_asset([{"name": "a.zip", "url": "u"}])["url"] == "u"
    assert b.pick_asset([{"name": "notes.txt", "url": "u"}]) is None


def test_summarize_release_skips_drafts():
    rels = [{"draft": True, "tag_name": "v3"}, {"draft": False, "tag_name": "v2", "html_url": "h", "published_at": "2026-01-02T00:00:00Z", "assets": []}]
    assert b.summarize_release(rels)["tag"] == "v2"
    assert b.summarize_release([]) is None


def test_latest_section_lists_newest_first_and_respects_the_limit():
    lines = b.render_latest({**CONFIG, "latest_count": 1}, "en", make_data()).split("\n")
    assert len(lines) == 1 and "**Beta** v9" in lines[0]


def test_screenshots_are_one_image_with_links_and_skip_missing_files(capsys):
    config = {**CONFIG, "screenshots": [{"repo": "Alpha", "path": "a.png", "alt": 'A "x"'}, {"repo": "Beta", "path": "nope.png", "alt": "n"}]}
    html = b.render_shots(config, make_data())
    assert html.count("<img") == 1 and 'srcset="img/screens.png"' in html and 'src="img/screens-light.png"' in html and "&quot;" in html
    assert '<a href="https://github.com/me/Alpha">Alpha</a>' in html
    assert "Beta" not in html and "nope.png" in capsys.readouterr().err


def test_extra_strips_get_their_own_numbered_images_alt_and_links():
    config = {**CONFIG, "screenshots": [{"repo": "Alpha", "path": "a.png", "alt": "A"}],
              "screenshot_groups": [{"name": "g2", "shots": [{"repo": "Alpha", "path": "a.png", "alt": "second"}]},
                                    {"name": "g3", "shots": [{"repo": "Beta", "path": "nope.png", "alt": "n"}]},
                                    {"name": "g4", "shots": [{"repo": "Alpha", "path": "a.png", "alt": "fourth"}]}]}
    html = b.render_shots(config, make_data())
    assert html.count("<img") == 3 and html.count("<picture>") == 3  # the strip with only missing files is dropped
    assert 'srcset="img/screens-2.png"' in html and 'src="img/screens-2-light.png"' in html
    assert 'srcset="img/screens-4.png"' in html and "screens-3" not in html  # numbering follows the config position
    assert "second" in html and "fourth" in html
    assert b.strip_files(1) == ("img/screens.png", "img/screens-light.png")


def test_strip_links_are_deduplicated_per_app_in_both_languages():
    shots = [{"repo": "Alpha", "path": "a.png", "alt": "1"}, {"repo": "Beta", "path": "b.png", "alt": "2"}, {"repo": "Alpha", "path": "a2.png", "alt": "3"}]
    links = b.strip_links("me", shots)
    assert links.count("Alpha</a>") == 1 and links.count("Beta</a>") == 1
    assert links.index("Alpha") < links.index("Beta") and " · " in links
    data = make_data()
    data.images.add(("Alpha", "a2.png"))
    for lang in ("en", "pl"):
        html = b.render_shots({**CONFIG, "screenshots": [shots[0], shots[2]]}, data, lang)
        assert html.count("<a href") == 1


def test_no_screenshots_renders_nothing():
    assert b.render_shots({**CONFIG, "screenshots": []}, make_data()) == ""


def test_language_shares_sum_to_100_and_group_the_tail():
    shares = b.language_shares(CONFIG, make_data(), top=2)
    assert [n for n, _ in shares] == ["Kotlin", "Python", ""]
    assert sum(p for _, p in shares) == pytest.approx(100)


def test_stats_svg_is_valid_xml_and_localized():
    from xml.dom import minidom
    for lang, title in (("en", "Languages by code size"), ("pl", "Języki wg wielkości kodu")):
        svg = b.render_stats_svg(CONFIG, lang, make_data())
        minidom.parseString(svg.encode())
        assert title in svg


def test_groups_render_labels_notes_and_drop_missing(capsys):
    lines = b.render_groups(CONFIG, "en", make_data()).split("\n")
    assert lines[0] == "- **Tools** - [Beta](https://github.com/me/Beta) · [Gamma Pro](https://github.com/me/Gamma) (local)"
    assert not any("Empty" in line for line in lines)  # group with only missing repos disappears
    assert "Missing" in capsys.readouterr().err


def test_new_repos_land_in_the_uncategorised_group():
    assert b.render_groups(CONFIG, "en", make_data()).split("\n")[-1] == "- **New** - [Delta](https://github.com/me/Delta)"


def test_groups_use_polish_titles():
    config = {**CONFIG, "groups": [{"title": "Tools", "title_pl": "Narzędzia", "items": ["Beta"]}], "uncategorised_title_pl": "Nowe"}
    text = b.render_groups(config, "pl", make_data())
    assert text.startswith("- **Narzędzia** -") and "- **Nowe** -" in text


def test_group_notes_are_translated():
    config = {**CONFIG, "groups": [{"title": "Tools", "items": [{"repo": "Beta", "note": "local", "note_pl": "lokalnie"}, {"repo": "Gamma", "note": "beta"}]}]}
    assert "/Beta) (local) ·" in b.render_groups(config, "en", make_data())
    polish = b.render_groups(config, "pl", make_data())
    assert "/Beta) (lokalnie) ·" in polish and "(local)" not in polish
    assert "/Gamma) (beta)" in polish  # no translation: the English note stays


def test_featured_repo_is_not_repeated_in_groups():
    assert "Alpha" not in b.render_groups(CONFIG, "en", make_data())


TEMPLATE = "intro\n<!-- LATEST:START -->\nold\n<!-- LATEST:END -->\n<!-- FEATURED:START -->\nold\n<!-- FEATURED:END -->\nmid\n<!-- MORE:START -->\nold\n<!-- MORE:END -->\noutro\n"


def test_build_fills_every_block_and_keeps_the_rest():
    out = b.build(CONFIG, "en", TEMPLATE, make_data())
    assert out.startswith("intro\n<!-- LATEST:START -->\n- 📦")
    assert "old" not in out
    assert out.endswith("<!-- MORE:END -->\noutro\n")
    assert "\nmid\n" in out



def test_build_is_idempotent():
    once = b.build(CONFIG, "en", TEMPLATE, make_data())
    assert b.build(CONFIG, "en", once, make_data()) == once


def test_build_tolerates_a_template_without_optional_blocks():
    out = b.build(CONFIG, "en", "<!-- FEATURED:START -->\n<!-- FEATURED:END -->\n", make_data())
    assert "| Project |" in out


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

# ── cards, spotlight, now, contributions ────────────────────────────────────
from datetime import date, timedelta  # noqa: E402

TODAY = date(2026, 12, 10)


def art_data(**kw):
    commits = [
        {"date": "2026-12-09T10:00:00Z", "repo": "Alpha", "sha": "a1", "msg": "Fix [thing] | pipes"},
        {"date": "2026-12-08T10:00:00Z", "repo": "Alpha", "sha": "a0", "msg": "older Alpha commit"},
        {"date": "2026-12-07T10:00:00Z", "repo": "Beta", "sha": "b1", "msg": "Merge branch x"},
        {"date": "2026-12-06T10:00:00Z", "repo": "Beta", "sha": "b0", "msg": "Beta work"},
        {"date": "2026-12-05T10:00:00Z", "repo": "Hidden", "sha": "h1", "msg": "secret"},
    ]
    return make_data(commits=commits, **kw)


def test_now_lists_the_newest_commit_per_repo_skipping_merges_and_excluded_repos():
    lines = b.render_now(CONFIG, "en", art_data()).split("\n")
    assert len(lines) == 2
    assert lines[0].startswith("- 🔧 [**Alpha**](https://github.com/me/Alpha/commit/a1) - Fix \\[thing\\] \\| pipes (2026-12-09)")
    assert "Beta work" in lines[1] and "Hidden" not in "\n".join(lines)


def test_contrib_block_is_empty_without_contributions_and_localized_with_them():
    assert b.render_contrib(CONFIG, "en", make_data()) == ""
    data = make_data(contribs=[{"repo": "o/r", "title": "Fix typo", "url": "https://x/1", "date": "2026-11-01"}])
    assert b.render_contrib(CONFIG, "pl", data).startswith("### 🤝 Wkład w cudze projekty")
    assert "[Fix typo](https://x/1) - o/r (2026-11-01)" in b.render_contrib(CONFIG, "en", data)


def test_spotlight_rotates_weekly_among_projects_with_an_image():
    config = {**CONFIG, "featured": [{"repo": "Alpha", "name": "Alpha App", "text": "does *a* thing", "stack": "Kotlin", "image": "a.png"},
                                     {"repo": "Beta", "name": "Beta App", "text": "other", "stack": "Py", "image": "b.png"},
                                     {"repo": "Delta", "name": "Delta App", "text": "no image", "stack": "Go"}]}
    data = make_data(thumbs={"Alpha": "a.png", "Beta": "b.png"})
    picks = {b.pick_spotlight(config, data, date(2026, 12, 7 + 7 * i))["name"] for i in range(4)}
    assert picks == {"Alpha App", "Beta App"}  # never the one without an image while others have one
    assert b.pick_spotlight({**config, "featured": []}, data, TODAY) is None


def test_spotlight_block_is_an_image_with_text_links_and_no_table():
    config = {**CONFIG, "featured": [{"repo": "Alpha", "name": "Alpha App", "text": "t", "stack": "K"}]}
    html = b.render_spotlight(config, "pl", make_data(releases={"Alpha": REL}), TODAY)
    assert 'src="img/spotlight-pl.svg"' in html and "<table" not in html
    assert "releases/tag/v1.2" in html and "release.apk" in html
    assert b.render_spotlight({**config, "featured": []}, "en", make_data(), TODAY) == ""


def test_cards_are_flowing_images_two_per_row_without_a_table():
    config = {**CONFIG, "featured": [{"repo": "Alpha", "name": "Alpha App", "text": "t", "stack": "K"}, {"repo": "Gone", "name": "Gone", "text": "t", "stack": "K"}]}
    html = b.render_cards(config, "pl", make_data())
    assert "<table" not in html and html.count("<img") == 1  # the deleted repo is skipped
    assert 'src="img/cards/pl/Alpha.svg"' in html and 'width="49%"' in html


def test_asset_kind_names_the_download():
    config = {**CONFIG, "featured": [{"repo": "Alpha", "name": "A", "text": "t", "stack": "K"}]}
    assert b.asset_kind(config, config["featured"][0], make_data(releases={"Alpha": REL})) == "APK"
    assert b.asset_kind(config, config["featured"][0], make_data(releases={"Alpha": None})) is None


def test_stale_image_rule():
    assert b.is_stale_image("2026-10-01T00:00:00Z", "2026-12-08T00:00:00Z")
    assert not b.is_stale_image("2026-11-20T00:00:00Z", "2026-12-08")


def test_art_files_cover_cards_terminal_tagline_and_activity(tmp_path):
    (tmp_path / "img").mkdir()
    for name in ("terminal", "terminal-compact"):
        (tmp_path / "img" / f"{name}.tpl.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'><!--FACTS--></svg>", encoding="utf-8")
    config = {**CONFIG, "featured": [CONFIG["featured"][0]], "outputs": [{"lang": "en", "activity": "img/activity.svg"}, {"lang": "pl", "activity": "img/activity-pl.svg"}]}
    files = b.art_files(config, art_data(), tmp_path, {}, TODAY)
    assert {"img/cards/en/Alpha.svg", "img/cards/pl/Alpha.svg", "img/activity.svg", "img/activity-pl.svg", "img/tagline.svg", "img/terminal.svg", "img/terminal-compact.svg", "img/spotlight-en.svg", "img/spotlight-pl.svg"} <= set(files)
    assert "last push yesterday" in files["img/terminal.svg"] and "Beta v9" in files["img/terminal.svg"]


def _run(ok, secs):
    return {"ok": ok, "secs": secs}


def test_parse_runs_drops_cancelled_and_computes_duration():
    runs = [{"conclusion": "success", "run_started_at": "2026-12-01T10:00:00Z", "updated_at": "2026-12-01T10:02:30Z"},
            {"conclusion": "cancelled", "run_started_at": "2026-12-01T10:00:00Z", "updated_at": "2026-12-01T10:00:05Z"},
            {"conclusion": "failure", "run_started_at": "2026-12-01T11:00:00Z", "updated_at": "2026-12-01T11:00:40Z"},
            {"conclusion": "success"}]
    parsed = b.parse_runs(runs)
    assert parsed == [{"ok": True, "secs": 150.0}, {"ok": False, "secs": 40.0}, {"ok": True, "secs": 0.0}]


def test_ci_health_numbers():
    m = b.ci_health({"A": [_run(True, 60), _run(True, 120)], "B": [_run(False, 30), _run(True, 90)], "C": []}, 3)
    assert m["runs"] == 4 and m["green"] == 75 and m["median_secs"] == 90
    assert m["red_now"] == ["B"] and m["dependabot"] == 3
    empty = b.ci_health({}, 0)
    assert empty["green"] is None and empty["median_secs"] is None and empty["red_now"] == []


def test_format_duration():
    assert b.format_duration(None) == "-" and b.format_duration(45) == "45s" and b.format_duration(125) == "2m 05s"


def test_devops_images_are_generated_when_configured():
    spec = {"pipeline_head": {"title": "Pipe"}, "pipeline": [{"title": "CI", "sub": "x"}, {"title": "Rel", "sub": "y", "sub_pl": "z"}],
            "stack_head": {"title": "Stack"}, "stack": [{"title": "Tailscale", "sub": "mesh"}], "chips": ["Docker"]}
    outputs = [{"lang": lang, "ci_health": f"img/ci-{lang}.svg", "infra": f"img/infra-{lang}.svg"} for lang in ("en", "pl")]
    files = b.art_files({**CONFIG, "infra": spec, "outputs": outputs}, make_data(ci_runs={"Alpha": [_run(True, 60)]}), Path("."), {}, TODAY)
    assert {"img/ci-en.svg", "img/ci-pl.svg", "img/infra-en.svg", "img/infra-pl.svg"} <= set(files)
    assert "100%" in files["img/ci-en.svg"] and "Tailscale" in files["img/infra-en.svg"]


SHA = "a" * 40


def test_analyze_workflows_counts_pinned_and_finds_codeql():
    flow = f"""jobs:
  a:
    steps:
      - uses: actions/checkout@{SHA}  # v5
      - uses: actions/setup-python@v6
      - uses: ./local-action
      - uses: docker://alpine:3
      - uses: github/codeql-action/analyze@{SHA}
"""
    r = b.analyze_workflows([flow, "name: x"])
    assert r == {"codeql": True, "uses": 3, "pinned": 2}
    assert b.analyze_workflows([]) == {"codeql": False, "uses": 0, "pinned": 0}


def test_posture_counts_only_fully_pinned_repos_with_workflows():
    sec = {"A": {"dependabot": True, "codeql": True, "workflows": 2, "uses": 3, "pinned": 3},
           "B": {"dependabot": True, "codeql": False, "workflows": 1, "uses": 2, "pinned": 1},
           "C": {"dependabot": False, "codeql": False, "workflows": 0, "uses": 0, "pinned": 0}}
    repos = [{"name": "A", "license": {"key": "mit"}}, {"name": "B"}, {"name": "C", "license": {"key": "mit"}}, {"name": "Other", "license": {"key": "mit"}}]
    assert b.posture(sec, repos) == {"repos": 3, "dependabot": 2, "codeql": 1, "pinned": 1, "with_flows": 2, "license": 2}


def test_delivery_metrics():
    today = date(2026, 12, 10)
    d = b.delivery(["2026-12-01", "2026-11-20", "2026-10-15", "2026-06-01"], [1.0, 3.0, 100.0], {"A": [{"ok": True, "secs": 1}, {"ok": False, "secs": 1}]}, today)
    assert d == {"releases_per_month": 1.0, "prereleases_per_month": 0.0, "pr_median_hours": 3.0, "prs": 3, "fail_pct": 50}
    # pre-releases are subtracted from the stable count and reported separately; old ones do not matter
    d = b.delivery(["2026-12-01", "2026-11-20", "2026-10-15", "2026-06-01"], [], {}, today, ["2026-11-20", "2026-10-15", "2026-06-01"])
    assert d["releases_per_month"] == 0.3 and d["prereleases_per_month"] == 0.7
    empty = b.delivery([], [], {}, today)
    assert empty["pr_median_hours"] is None and empty["fail_pct"] is None and empty["releases_per_month"] == 0


def test_format_hours():
    assert b.format_hours(None) == "-" and b.format_hours(0.5) == "30m" and b.format_hours(5.25) == "5.2h" and b.format_hours(72) == "3.0d"


def test_dora_and_security_images_are_generated_when_configured():
    outputs = [{"lang": lang, "dora": f"img/dora-{lang}.svg", "security": f"img/sec-{lang}.svg"} for lang in ("en", "pl")]
    data = make_data(pr_hours=[2.0], security={"Alpha": {"dependabot": True, "codeql": False, "workflows": 1, "uses": 1, "pinned": 0}})
    files = b.art_files({**CONFIG, "outputs": outputs}, data, Path("."), {}, TODAY)
    assert {"img/dora-en.svg", "img/dora-pl.svg", "img/sec-en.svg", "img/sec-pl.svg"} <= set(files)
    assert "1/1" in files["img/sec-en.svg"] and "2.0h" in files["img/dora-en.svg"] and "pre-releases" in files["img/dora-en.svg"]
    no_sec = b.art_files({**CONFIG, "outputs": outputs}, make_data(), Path("."), {}, TODAY)
    assert "img/sec-en.svg" not in no_sec  # nothing scanned: no misleading 0/0 tiles


# ── history and trend tile ──────────────────────────────────────────────────
SEC = {"Alpha": {"dependabot": True, "codeql": True, "workflows": 1, "uses": 2, "pinned": 2}, "Beta": {"dependabot": False, "codeql": False, "workflows": 1, "uses": 1, "pinned": 0}}
RUNS = {"Alpha": [{"ok": True, "secs": 60.0, "day": "2026-12-09"}, {"ok": False, "secs": 30.0, "day": "2026-12-09"}, {"ok": True, "secs": 90.0, "day": "2026-12-08"},
                  {"ok": True, "secs": 10.0, "day": "2026-12-10"}, {"ok": True, "secs": 10.0, "day": "2026-10-01"}]}


def day_entry(day, **kw):
    return {"date": day, "repos": 2, "dependabot": 1, "codeql": 1, "pinned": 1, "with_flows": 2, "license": 0, "ci_green": 90, "ci_median_secs": 60, "dependabot_open": 0, **kw}


def test_parse_runs_keeps_the_utc_day_when_known():
    runs = [{"conclusion": "success", "created_at": "2026-12-09T23:59:00Z", "run_started_at": "2026-12-09T23:59:00Z", "updated_at": "2026-12-10T00:00:00Z"}]
    assert b.parse_runs(runs)[0]["day"] == "2026-12-09"


def test_history_entry_records_posture_and_ci():
    e = b.history_entry(TODAY, SEC, [repo("Alpha", license={"k": 1}), repo("Beta")], {"Alpha": [{"ok": True, "secs": 60.0}, {"ok": False, "secs": 20.0}]}, 3)
    assert e == {"date": "2026-12-10", "repos": 2, "dependabot": 1, "codeql": 1, "pinned": 1, "with_flows": 2, "license": 1, "ci_green": 50, "ci_median_secs": 60, "dependabot_open": 3}
    assert b.supply_coverage(e) == 50.0  # (50 + 50 + 50) / 3


def test_supply_coverage_is_none_without_posture():
    assert b.supply_coverage({"date": "2026-12-01", "ci_green": 100, "backfilled": True}) is None
    assert b.supply_coverage(day_entry("2026-12-01", with_flows=0)) is None


def test_history_appends_once_per_utc_day_and_keeps_the_first_entry():
    first = day_entry("2026-12-10")
    h = b.update_history([], first)
    assert h == [first]
    assert b.update_history(h, day_entry("2026-12-10", ci_green=10)) == [first]  # second run of the day: no change
    assert b.update_history(h, day_entry("2026-12-11"))[-1]["date"] == "2026-12-11"


def test_history_is_ordered_and_capped_to_365_entries():
    start = date(2025, 1, 1)
    h = []
    for i in range(400):
        h = b.update_history(h, day_entry((start + timedelta(days=399 - i)).isoformat()))  # deliberately out of order
    assert len(h) == 365
    days = [e["date"] for e in h]
    assert days == sorted(days) and days[-1] == (start + timedelta(days=399)).isoformat()


def test_backfill_marks_points_and_only_covers_ci_in_the_last_30_days_before_today():
    fill = b.backfill_ci(RUNS, TODAY)
    assert fill == [{"date": "2026-12-08", "ci_green": 100, "backfilled": True}, {"date": "2026-12-09", "ci_green": 50, "backfilled": True}]  # not today, not 70 days ago
    assert all(set(e) == {"date", "ci_green", "backfilled"} for e in fill)  # no invented posture numbers


def test_backfill_never_overwrites_real_days_and_stops_before_the_first_real_one():
    real = day_entry("2026-12-09", ci_green=77)
    h = b.update_history([real], None, b.backfill_ci(RUNS, TODAY, "2026-12-09"))
    assert [e["date"] for e in h] == ["2026-12-08", "2026-12-09"] and h[1] == real and h[0]["backfilled"]
    assert b.update_history([real], None, b.backfill_ci(RUNS, TODAY))[1] == real


def test_history_file_roundtrip_is_deterministic(tmp_path):
    path = tmp_path / "data" / "history.json"
    assert b.load_history(path) == []  # missing file
    path.parent.mkdir()
    path.write_text("not json", encoding="utf-8")
    assert b.load_history(path) == []
    h = [day_entry("2026-12-10"), day_entry("2026-12-09")]
    text = b.dump_history(h)
    path.write_text(text, encoding="utf-8")
    assert b.load_history(path) == h and b.dump_history(b.load_history(path)) == text and text.endswith("\n")


def test_trend_tile_with_no_or_one_point_shows_a_message():
    lab = b.LABELS["en"]
    for history in ([], [day_entry("2026-12-10")]):
        svg = b.trend_tile(history, lab)
        assert "check back in a few days" in svg and "<polyline" not in svg and "<line" not in svg
        assert "<title" in svg and "<desc" in svg
    assert "Zbieram dane" in b.trend_tile([], b.LABELS["pl"])


def test_trend_tile_draws_lines_labels_and_marks_reconstructed_segments():
    import xml.dom.minidom as minidom

    history = [{"date": f"2026-12-0{i}", "ci_green": 80 + i, "backfilled": True} for i in range(1, 9)] + [day_entry("2026-12-09", ci_green=95), day_entry("2026-12-10", ci_green=100, dependabot=2, codeql=2, pinned=2)]
    svg = b.trend_tile(history, b.LABELS["en"])
    minidom.parseString(svg)  # well-formed
    assert "stroke-dasharray" in svg and "dashed = reconstructed" in svg  # backfill is visible
    assert "100%" in svg and "supply-chain coverage" in svg and "green runs on main" in svg
    assert "2026-12-01" in svg and "2026-12-10" in svg  # x axis labels
    assert "<desc" in svg and "100%" in svg.split("</desc>")[0]  # latest values in the accessible description
    pure = b.trend_tile([day_entry("2026-12-09"), day_entry("2026-12-10")], b.LABELS["en"])
    assert "stroke-dasharray" not in pure and "dashed =" not in pure


def test_trend_images_are_generated_when_configured_and_not_without_history():
    outputs = [{"lang": lang, "trend": f"img/trend-{lang}.svg"} for lang in ("en", "pl")]
    cfg = {**CONFIG, "outputs": outputs}
    files = b.art_files(cfg, make_data(), Path("."), {}, TODAY, None, [day_entry("2026-12-09"), day_entry("2026-12-10")])
    assert {"img/trend-en.svg", "img/trend-pl.svg"} <= set(files) and "Trend w czasie" in files["img/trend-pl.svg"]
    assert "img/trend-en.svg" not in b.art_files(cfg, make_data(), Path("."), {}, TODAY)


# ── OpenSSF Scorecard column ────────────────────────────────────────────────
import io  # noqa: E402
import json  # noqa: E402
import urllib.error  # noqa: E402
import xml.etree.ElementTree as ET  # noqa: E402


class FakeResp(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def test_parse_scorecard_accepts_only_a_real_score():
    assert b.parse_scorecard({"score": 7.9, "checks": []}) == 7.9
    assert b.parse_scorecard({"score": 0}) == 0.0
    for bad in (None, [], {}, {"score": None}, {"score": "7"}, {"score": True}, {"score": -1}, {"score": 11}):
        assert b.parse_scorecard(bad) is None


def test_fetch_scorecard_reads_the_score_from_the_api(monkeypatch):
    seen = {}

    def fake_open(req, timeout):
        seen["url"], seen["timeout"] = req.full_url, timeout
        return FakeResp(json.dumps({"score": 3.9}).encode())

    monkeypatch.setattr(b.urllib.request, "urlopen", fake_open)
    assert b.fetch_scorecard("me", "Alpha") == 3.9
    assert seen["url"] == "https://api.securityscorecards.dev/projects/github.com/me/Alpha"
    assert seen["timeout"] <= 30


def test_fetch_scorecard_404_is_silent_none(monkeypatch, capsys):
    def fake_open(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 404, "Not Found", {}, None)

    monkeypatch.setattr(b.urllib.request, "urlopen", fake_open)
    assert b.fetch_scorecard("me", "Alpha") is None
    assert capsys.readouterr().err == ""


@pytest.mark.parametrize("exc", [TimeoutError("slow"), urllib.error.URLError("down"), ConnectionResetError("reset")])
def test_fetch_scorecard_timeout_and_network_errors_never_raise(monkeypatch, capsys, exc):
    def fake_open(req, timeout):
        raise exc

    monkeypatch.setattr(b.urllib.request, "urlopen", fake_open)
    assert b.fetch_scorecard("me", "Alpha") is None
    assert "::warning::scorecard Alpha" in capsys.readouterr().err


def test_fetch_scorecard_500_and_bad_json_are_none(monkeypatch):
    def server_error(req, timeout):
        raise urllib.error.HTTPError(req.full_url, 500, "boom", {}, None)

    monkeypatch.setattr(b.urllib.request, "urlopen", server_error)
    assert b.fetch_scorecard("me", "Alpha") is None
    monkeypatch.setattr(b.urllib.request, "urlopen", lambda req, timeout: FakeResp(b"<html>nope"))
    assert b.fetch_scorecard("me", "Alpha") is None


class ScanApi:
    def __init__(self, sha="abc", lite=False):
        self.sha, self.lite, self.paths = sha, lite, []

    def try_get(self, path, default=None):
        self.paths.append(path)
        return {"workflow_runs": [{"head_sha": self.sha}] if self.sha else []}


def scorecard_service(monkeypatch, scores):
    """scores: commit ("" = newest) -> score; anything else is a 404."""
    monkeypatch.setattr(b, "fetch_scorecard", lambda owner, repo, timeout=15, commit="": scores.get(commit))


def test_fetch_scorecard_can_ask_for_one_commit(monkeypatch):
    seen = []
    monkeypatch.setattr(b.urllib.request, "urlopen", lambda req, timeout: seen.append(req.full_url) or FakeResp(b'{"score": 7}'))
    assert b.fetch_scorecard("me", "Alpha", commit="abc") == 7.0
    assert seen == ["https://api.securityscorecards.dev/projects/github.com/me/Alpha?commit=abc"]


def test_latest_scorecard_falls_back_to_the_last_scanned_commit(monkeypatch, tmp_path):
    cache, api = b.KeyedCache(tmp_path / "c.json"), ScanApi()
    scorecard_service(monkeypatch, {"abc": 7.2})  # the newest commit is a generated one, nobody scanned it
    assert b.latest_scorecard("me", "Alpha", "main", api, cache) == 7.2
    assert "/workflows/scorecard.yml/runs?branch=main&status=success" in api.paths[0]
    scorecard_service(monkeypatch, {"": 8.0})
    api.paths.clear()
    assert b.latest_scorecard("me", "Alpha", "main", api, cache) == 8.0
    assert api.paths == []  # no extra request while the newest commit has a score


def test_latest_scorecard_keeps_the_last_known_score(monkeypatch, tmp_path):
    path = tmp_path / "c.json"
    cache = b.KeyedCache(path)
    scorecard_service(monkeypatch, {"": 6.5})
    b.latest_scorecard("me", "Alpha", "main", ScanApi(), cache)
    cache.save()
    scorecard_service(monkeypatch, {})
    for api in (ScanApi(), ScanApi(sha=""), ScanApi(lite=True)):
        cache = b.KeyedCache(path)
        assert b.latest_scorecard("me", "Alpha", "main", api, cache) == 6.5
        assert not cache.save()  # still in the file after pruning
    assert b.latest_scorecard("me", "Never", "main", ScanApi(), b.KeyedCache(path)) is None
    assert b.latest_scorecard("me", "Alpha", "main", ScanApi(), None) is None


@pytest.mark.parametrize("score,text,colour", [(0.0, "0.0", "#e05d44"), (4.9, "4.9", "#dfb317"), (7.2, "7.2", "#a4a61d"), (8.0, "8.0", "#97ca00"), (10.0, "10.0", "#4c1")])
def test_scorecard_badge_shows_the_score(score, text, colour):
    import build_art

    svg = build_art.scorecard_badge_svg(score)
    ET.fromstring(svg)
    assert f">{text}</text>" in svg and colour in svg


def test_scorecard_cell_links_the_viewer_or_shows_a_dash():
    cell = b.scorecard_cell("me", "Alpha", 7.94)
    assert cell == '[7.9](https://scorecard.dev/viewer/?uri=github.com/me/Alpha "OpenSSF Scorecard")'
    assert b.scorecard_cell("me", "Alpha", 10.0).startswith("[10.0](")
    assert b.scorecard_cell("me", "Alpha", None) == "-"


def test_featured_table_has_a_scorecard_column_in_both_languages():
    data = make_data(scorecards={"Alpha": 7.9})
    en = b.render_featured(CONFIG, "en", data).split("\n")
    assert en[0].endswith("| CI | Scorecard |")
    assert en[1].endswith("| :-: |")
    assert en[2].endswith("| [7.9](https://scorecard.dev/viewer/?uri=github.com/me/Alpha \"OpenSSF Scorecard\") |")
    pl = b.render_featured(CONFIG, "pl", make_data()).split("\n")
    assert pl[0] == "| Projekt | Co to jest | Stos | Wersja | CI | Scorecard |"
    assert pl[2].endswith("| - |")
    assert all(len(row.split(" | ")) == len(en[0].split(" | ")) for row in en[2:])


def test_scorecard_column_can_be_switched_off():
    lines = b.render_featured({**CONFIG, "scorecard_column": False}, "en", make_data(scorecards={"Alpha": 7.9})).split("\n")
    assert lines[0] == "| Project | What it is | Stack | Latest | CI |"
    assert lines[1] == "| :-- | :-- | :-- | :-- | :-- |"
    assert "scorecard" not in lines[2].lower()


def test_labels_exist_in_every_language():
    for lang in b.LABELS:
        assert b.LABELS[lang]["scorecard"] and b.LABELS[lang]["scorecard_tip"]


# ── uptime probe and tile ───────────────────────────────────────────────────
class ProbeResp:
    def __init__(self, status):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


def fake_opener(plan, seen=None):
    """plan: {(method, url): status int | Exception}"""
    def opener(req, timeout=None):
        if seen is not None:
            seen.append((req.get_method(), req.full_url, timeout))
        outcome = plan[(req.get_method(), req.full_url)]
        if isinstance(outcome, Exception):
            raise outcome
        return ProbeResp(outcome)
    return opener


def ticking(step=0.25):
    t = iter(x * step for x in range(100))
    return lambda: next(t)


def http_error(code):
    import urllib.error
    return urllib.error.HTTPError("u", code, "x", {}, None)


def test_probe_treats_2xx_and_3xx_as_up_and_4xx_5xx_as_down():
    import urllib.error
    seen = []
    plan = {("HEAD", "https://a"): 200, ("HEAD", "https://b"): http_error(302), ("HEAD", "https://c"): http_error(503), ("HEAD", "https://d"): http_error(404)}
    for url, ok in (("https://a", True), ("https://b", True), ("https://c", False), ("https://d", False)):
        r = b.probe_site(url, fake_opener(plan, seen), ticking())
        assert r["ok"] is ok and r["ms"] == 250
    assert all(t == 10 for _, _, t in seen) and all(m == "HEAD" for m, _, _ in seen)


def test_probe_falls_back_to_get_when_head_is_refused():
    seen = []
    plan = {("HEAD", "https://a"): http_error(405), ("GET", "https://a"): 200}
    assert b.probe_site("https://a", fake_opener(plan, seen), ticking())["ok"] is True
    assert [m for m, _, _ in seen] == ["HEAD", "GET"]


def test_probe_network_errors_are_unknown_and_never_raise():
    import socket
    import urllib.error
    for exc in (urllib.error.URLError("dns"), socket.timeout("slow"), ConnectionResetError(), ValueError("bad url")):
        assert b.probe_site("https://a", fake_opener({("HEAD", "https://a"): exc}), ticking()) == {"ok": None, "ms": None}


def test_probe_sites_keeps_order_and_survives_a_crashing_probe():
    sites = [{"name": "A", "url": "https://a"}, {"name": "B", "url": "https://b"}]
    res = b.probe_sites(sites, lambda url: {"ok": url == "https://a", "ms": 5})
    assert list(res) == ["A", "B"] and res["A"]["ok"] is True and res["B"]["ok"] is False
    def boom(url):
        raise RuntimeError("x")
    assert b.probe_sites(sites, boom) == {"A": {"ok": None, "ms": None}, "B": {"ok": None, "ms": None}}
    assert b.probe_sites([], boom) == {}


def test_uptime_sample_keeps_latency_zero_for_down_and_drops_unknown():
    probes = {"A": {"ok": True, "ms": 120}, "B": {"ok": False, "ms": 30}, "C": {"ok": None, "ms": None}}
    assert b.uptime_sample(probes) == {"A": 120, "B": 0}
    assert "uptime" not in b.history_entry(TODAY, SEC, [repo("Alpha")], {}, 0, {"C": {"ok": None, "ms": None}})
    assert b.history_entry(TODAY, SEC, [repo("Alpha")], {}, 0, probes)["uptime"] == {"A": 120, "B": 0}


def test_history_adds_a_missing_uptime_sample_to_todays_entry_only_once():
    first = day_entry("2026-12-10")
    h = b.update_history([], first)
    h = b.update_history(h, {**day_entry("2026-12-10", ci_green=1), "uptime": {"A": 100}})
    assert h == [{**first, "uptime": {"A": 100}}]  # first entry stays, uptime added
    assert b.update_history(h, {**first, "uptime": {"A": 0}}) == h  # an existing sample is never overwritten


def test_availability_counts_up_over_known_samples_in_the_window():
    h = [{"date": "2026-10-01", "uptime": {"A": 0}}, {"date": "2026-12-08", "uptime": {"A": 100}}, {"date": "2026-12-09", "uptime": {"A": 0}},
         {"date": "2026-12-10", "uptime": {"A": 90, "B": 50}}, {"date": "2026-12-11"}]
    d = date(2026, 12, 11)
    assert b.availability(h, "A", d, min_samples=1) == 67  # the October sample is outside 30 days
    assert b.availability(h, "B", d, min_samples=1) == 100 and b.availability(h, "Z", d, min_samples=1) is None
    assert b.availability(h, "A", d) is None  # 3 samples are too few for a percentage


def test_availability_needs_seven_daily_samples():
    d = date(2026, 12, 11)
    h = [{"date": f"2026-12-{day:02d}", "uptime": {"A": 100 if day != 5 else 0}} for day in range(1, 7)]
    assert b.availability(h, "A", d) is None and len(b.uptime_samples(h, "A", d)) == 6
    h.append({"date": "2026-12-07", "uptime": {"A": 100}})
    assert b.availability(h, "A", d) == 86


def test_latency_band_is_coarse():
    assert [b.latency_band(x) for x in (None, 120, 700, 1500, 5000)] == ["-", "<0.5 s", "<1 s", "<3 s", ">3 s"]


# ── homelab section ─────────────────────────────────────────────────────────
HOMELAB = {"homelab": {"services": [
    {"name": "Alpha", "kind": "public", "text": "Music server", "text_pl": "Serwer muzyki", "stack": "Navidrome", "repo": "Alpha-Docs", "probe_url": "https://a.example"},
    {"name": "Beta & Co", "kind": "public", "text": "Media server", "stack": "Jellyfin", "probe_url": "https://b.example"},
    {"name": "Zeta", "kind": "public", "text": "Odd one out"},
    {"name": "Gamma", "kind": "private", "text": "SECRET DETAIL", "stack": "SECRET STACK"},
    {"name": "Delta", "kind": "private"},
]}}
PROBES = {"Alpha": {"ok": True, "ms": 120}, "Beta & Co": {"ok": False, "ms": 40}}
UP_HIST = [{"date": "2026-12-10", "uptime": {"Alpha": 120, "Beta & Co": 0}}]


def test_homelab_counts_and_summary_come_from_the_config():
    assert b.homelab_counts(HOMELAB) == (5, 3)
    assert b.homelab_summary(HOMELAB, "en") == "5 services on one home server, 3 public through Cloudflare tunnels"
    assert b.homelab_summary(HOMELAB, "pl") == "5 usług na jednym serwerze domowym, 3 publicznych przez tunele Cloudflare"
    assert b.homelab_counts({}) == (0, 0) and b.homelab_counts({"homelab": {"services": [{"kind": "public"}]}}) == (0, 0)  # nameless entries are ignored


def test_homelab_tile_describes_public_services_and_shows_private_ones_by_name_only():
    en = b.homelab_tile(HOMELAB, "en")
    assert "Music server" in en and "Navidrome" in en and "Beta &amp; Co" in en and "Gamma" in en and "Delta" in en
    assert "SECRET" not in en and "SECRET" not in b.homelab_tile(HOMELAB, "pl")  # a private service never leaks text or stack
    assert "5 services on one home server" in en and "—" not in en and en.startswith("<svg")
    assert en.count("5 services on one home server") == 2  # subtitle and the accessible description, once each
    pl = b.homelab_tile(HOMELAB, "pl")
    assert "Serwer muzyki" in pl and "Media server" in pl and "publiczna" in pl  # falls back to the English text
    assert b.homelab_tile(HOMELAB, "en") == en and b.homelab_tile({}, "en") is None


def test_summary_names_the_home_server_or_counts_machines_and_chips_show_other_hosts():
    one = {"homelab": {**HOMELAB["homelab"], "host": "Box"}}
    assert b.homelab_summary(one, "en") == "5 services on one Box home server, 3 public through Cloudflare tunnels"
    assert b.homelab_summary(one, "pl") == "5 usług na jednym serwerze domowym Box, 3 publicznych przez tunele Cloudflare"
    extra = [{"name": "Pc", "kind": "private", "host": "gaming PC", "host_pl": "PC do gier"}, {"name": "Pi", "kind": "private", "host": "OctoPi"}]
    many = {"homelab": {"host": "Box", "services": HOMELAB["homelab"]["services"] + extra}}
    assert b.homelab_summary(many, "en") == "7 services on 3 machines, 3 public through Cloudflare tunnels"
    assert b.homelab_summary(many, "pl") == "7 usług na 3 maszynach, 3 publicznych przez tunele Cloudflare"
    en, pl = b.homelab_tile(many, "en"), b.homelab_tile(many, "pl")
    assert "Pc (gaming PC)" in en and "Pi (OctoPi)" in en and "Pc (PC do gier)" in pl and "Box · public" in en and "Box · publiczna" in pl
    assert "Gamma (" not in en  # private services on the home server need no host


def test_probed_service_shows_live_status_on_its_card_and_the_rest_stays_grey():
    en = b.homelab_tile(HOMELAB, "en", PROBES, UP_HIST, TODAY)
    assert "up, under 0.5 s" in en and "1 day of data collected" in en and "#b8bb26" in en
    assert en.count("#b8bb26") >= 3 and "100% available" not in en  # one sample is not 30-day availability
    assert ">down<" in en and en.count("1 day of data collected") == 2 and "#fb4934" in en and "elsewhere" not in en.lower()
    assert "Zeta" in en and "not monitored" not in en  # no probe: grey dot, no status text, never a fake green
    assert 'width="654"' in en and en.count('width="326"') == 2  # two cards share a row, the odd third one spans it

    plain = b.homelab_tile(HOMELAB, "en", {}, [], TODAY)  # probes failed or missing: unknown, never a failed build
    assert "#b8bb26" not in plain and "no data" in plain and "up, under" not in plain
    pl = b.homelab_tile(HOMELAB, "pl", PROBES, UP_HIST, TODAY)
    assert "działa, poniżej 0.5 s" in pl and "1 dzień zbierania danych" in pl  and "Kropka: zielona" in pl
    assert "green = up, red = down, grey = no data" in en and "after 7 days" in en


def test_probe_status_shows_availability_from_seven_samples_only():
    lab = b.LABELS["en"]
    hist = [{"date": f"2026-12-{d:02d}", "uptime": {"Alpha": 700 if d != 3 else 0}} for d in range(1, 8)]
    assert b.probe_status("Alpha", PROBES, hist, lab, TODAY)[1:] == ("up, under 0.5 s", "86% available over 30 days", "ok")
    assert b.probe_status("Alpha", PROBES, hist[:6], lab, TODAY)[2] == "6 days of data collected"
    assert b.probe_status("Nope", {}, [], lab, TODAY) == ("#a89984", "no data", "", "?")
    assert b.probe_status("Alpha", PROBES, hist, b.LABELS["pl"], TODAY)[1:3] == ("działa, poniżej 0.5 s", "86% dostępności przez 30 dni")


def test_probe_targets_come_from_the_service_entries():
    assert b.probe_targets(HOMELAB) == [{"name": "Alpha", "url": "https://a.example"}, {"name": "Beta & Co", "url": "https://b.example"}]
    assert b.probe_targets({}) == [] and b.homelab_counts(HOMELAB) == (5, 3)


def test_homelab_tile_has_no_private_section_when_everything_is_public():
    only_public = {"homelab": {"services": HOMELAB["homelab"]["services"][:2]}}
    svg = b.homelab_tile(only_public, "en")
    assert "Private, not exposed" not in svg and "<circle" in svg


def test_homelab_markdown_links_the_repos_and_the_block_and_image_are_optional():
    cfg = {**CONFIG, **HOMELAB}
    md = b.render_homelab(cfg, "en", make_data())
    assert "Cloudflare" not in md and "Gamma" not in md and "services on one" not in md  # the summary lives in the tile only
    assert md.count("<a ") == 1
    assert f'href="https://github.com/{CONFIG["owner"]}/Alpha-Docs">Alpha-Docs</a>' in md
    assert b.render_homelab(CONFIG, "en", make_data()) == "" and b.render_homelab({**CONFIG, **{"homelab": {"services": [{"name": "X", "kind": "public"}]}}}, "en", make_data()) == ""
    assert "Dokumentacja i klienci" in b.render_homelab(cfg, "pl", make_data())
    tpl = "a\n<!-- HOMELAB:START -->\n<!-- HOMELAB:END -->\nb\n"
    assert "Alpha-Docs" in b.build(cfg, "en", tpl, make_data())
    assert b.build(CONFIG, "en", "no block here\n", make_data()) == "no block here\n"
    out = {"outputs": [{"lang": "en", "homelab": "img/homelab.svg"}]}
    assert "img/homelab.svg" in b.art_files({**cfg, **out}, make_data(), Path("."), {}, TODAY)
    assert "img/homelab.svg" not in b.art_files({**CONFIG, **out}, make_data(), Path("."), {}, TODAY)


def test_homelab_config_in_the_repo_leaks_no_internals():
    import json, re
    root = Path(__file__).resolve().parent.parent
    cfg = json.loads((root / "profile.config.json").read_text(encoding="utf-8"))
    services = cfg["homelab"]["services"]
    text = json.dumps(services).lower()
    assert not re.search(r"\b\d{1,3}(\.\d{1,3}){3}\b|:\d{2,5}\b|\.ts\.net|tunnel|localhost", re.sub(r"https://(piterfy\.prosinski\.eu|bezfiltra\.beer)", "", text))  # no IPs, ports, URLs or topology
    assert all(s["kind"] in ("public", "private") for s in services)
    assert all(set(s) <= {"name", "kind", "stack", "host", "host_pl"} for s in services if s["kind"] == "private")  # private: name, never a description
    urls = [s["probe_url"] for s in services if s.get("probe_url")]
    assert urls == ["https://piterfy.prosinski.eu", "https://bezfiltra.beer"]  # the only hostnames that appear in the profile
    assert "uptime" not in cfg and not any("uptime" in o for o in cfg["outputs"])
