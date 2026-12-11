"""Tests for scripts/fleet_watchdog.py: red detection, rendering and issue sync with mocked API, no network."""

import sys
import urllib.error
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import fleet_watchdog as f  # noqa: E402

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)


def run(wf, conclusion, day, name="CI", event="push"):
    return {
        "workflow_id": wf, "name": name, "event": event, "conclusion": conclusion,
        "created_at": f"2026-12-{day:02d}T10:00:00Z", "html_url": f"https://x/runs/{wf}-{day}",
    }


def test_two_failures_in_a_row_are_red_and_since_is_the_start_of_the_streak():
    runs = [run(1, "failure", 10), run(1, "failure", 9), run(1, "failure", 8), run(1, "success", 7)]
    red = f.find_red(runs, NOW)
    assert red == [{"workflow": "CI", "url": "https://x/runs/1-10", "since": "2026-12-08T10:00:00Z"}]


def test_single_failure_or_recovered_workflow_is_not_red():
    assert f.find_red([run(1, "failure", 10), run(1, "success", 9)], NOW) == []
    assert f.find_red([run(1, "success", 10), run(1, "failure", 9), run(1, "failure", 8)], NOW) == []
    assert f.find_red([run(1, "failure", 10)], NOW) == []


def test_cancelled_scheduled_pr_and_ignored_workflows_say_nothing():
    runs = [
        run(1, "cancelled", 10), run(1, "failure", 9), run(1, "failure", 8),  # cancelled is skipped
        run(2, "failure", 10, event="schedule"), run(2, "failure", 9, event="schedule"),
        run(3, "failure", 10, name="Scorecard supply-chain security"), run(3, "failure", 9, name="Scorecard supply-chain security"),
        run(4, "failure", 10, name="Dependabot automerge"), run(4, "failure", 9, name="Dependabot automerge"),
        run(5, "failure", 10, name="Fleet watchdog"), run(5, "failure", 9, name="Fleet watchdog"),
    ]
    assert [r["workflow"] for r in f.find_red(runs, NOW)] == ["CI"]


def test_workflows_are_judged_separately_and_stale_failures_are_dropped():
    runs = [run(1, "failure", 10), run(1, "failure", 9), run(2, "success", 10, name="Build"), run(2, "failure", 9, name="Build")]
    assert [r["workflow"] for r in f.find_red(runs, NOW)] == ["CI"]
    old = [{**run(1, "failure", 1), "created_at": "2026-08-01T00:00:00Z"}, {**run(1, "failure", 1), "created_at": "2026-07-30T00:00:00Z"}]
    assert f.find_red(old, NOW) == []


class FakeApi:
    def __init__(self, repos, runs, issues=()):
        self.repos, self.runs, self.issues, self.calls = repos, runs, list(issues), []

    def __call__(self, method, path, token, body=None):
        self.calls.append((method, path, body))
        if path.startswith("/users/"):
            return self.repos
        if "/actions/runs" in path:
            name = path.split("/")[3]
            if isinstance(self.runs.get(name), int):
                raise urllib.error.HTTPError(path, self.runs[name], "err", {}, None)
            return {"workflow_runs": self.runs.get(name, [])}
        if method == "GET":
            return self.issues
        if method == "POST" and path.endswith("/issues"):
            return {"number": 7}
        return {}


def repo(name, **kw):
    return {"name": name, "default_branch": "main", "archived": False, "fork": False, "private": False, **kw}


def test_scan_skips_archived_forks_and_collects_rows_and_errors():
    api = FakeApi(
        [repo("a"), repo("b", archived=True), repo("c", fork=True), repo("d"), repo("e")],
        {"a": [run(1, "failure", 10), run(1, "failure", 9)], "d": 403, "e": [run(1, "success", 10)]},
    )
    rows, errors = f.scan("me", "t", NOW, api)
    assert rows == [("a", "CI", "https://x/runs/1-10", "2026-12-09T10:00:00Z")]
    assert errors == ["d: HTTP 403"]
    assert not any("/b/" in c[1] or "/c/" in c[1] for c in api.calls)


def test_render_has_one_row_per_red_repo_and_no_long_dashes():
    body = f.render([("a", "CI", "https://x/1", "2026-12-09T10:00:00Z")], "me")
    assert "| [a](https://github.com/me/a) | CI | [run](https://x/1) | 2026-12-09 10:00:00 |" in body
    assert "\u2014" not in body


ROWS = [("a", "CI", "https://x/1", "2026-12-09T10:00:00Z")]


def test_sync_opens_updates_in_place_and_closes():
    api = FakeApi([], {})
    assert f.sync_issue(ROWS, "me", "me/me", "t", api) == "opened #7"
    assert ("POST", "/repos/me/me/issues", {"title": f.TITLE, "body": f.render(ROWS, "me")}) in api.calls

    issue = {"number": 5, "title": f.TITLE, "body": "old"}
    api = FakeApi([], {}, [{"number": 1, "title": f.TITLE, "pull_request": {}}, issue])
    assert f.sync_issue(ROWS, "me", "me/me", "t", api) == "updated #5"
    assert api.calls[-1][0] == "PATCH"

    api = FakeApi([], {}, [{**issue, "body": f.render(ROWS, "me")}])
    assert f.sync_issue(ROWS, "me", "me/me", "t", api) == "#5 already up to date"

    api = FakeApi([], {}, [issue])
    assert f.sync_issue([], "me", "me/me", "t", api) == "closed #5"
    assert [c[0] for c in api.calls[1:]] == ["POST", "PATCH"]
    assert f.sync_issue([], "me", "me/me", "t", FakeApi([], {})) == "green, no issue open"


def test_main_never_closes_the_issue_on_partial_data(capsys):
    api = FakeApi([repo("d")], {"d": 500}, [{"number": 5, "title": f.TITLE, "body": "x"}])
    assert f.main(["--owner", "me", "--issue-repo", "me/me"], api) == 0
    assert all(c[0] == "GET" for c in api.calls)
    assert "leaving the issue" in capsys.readouterr().out
