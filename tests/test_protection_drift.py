"""Tests for scripts/protection_drift.py and the protection tile of build_readme.py: mocked API, no network."""

import json
import sys
import urllib.error
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_readme as b  # noqa: E402
import test_build_readme as mk  # noqa: E402
from ghapi import MISS, Api  # noqa: E402
import protection_drift as p  # noqa: E402

LINT = ["lint / actionlint", "lint / zizmor"]


def repo(name, **kw):
    return {"name": name, "default_branch": "main", "archived": False, "fork": False, "private": False, **kw}


def branch(protected=True, contexts=("CI", *LINT), sha="s1"):
    rsc = {"enforcement_level": "non_admins", "contexts": list(contexts), "checks": [{"context": c, "app_id": 1} for c in contexts]}
    return {"protected": protected, "commit": {"sha": sha}, "protection": {"enabled": protected, "required_status_checks": rsc if protected else {"contexts": [], "checks": []}}}


class FakeApi:
    """branches: repo -> branch json (or an HTTP status int); runs: sha -> check names; statuses: sha -> contexts; pulls: repo -> [head sha]."""

    def __init__(self, repos, branches, runs, statuses=None, pulls=None, remaining=5000):
        self.repos, self.branches, self.runs, self.statuses, self.pulls, self.remaining = repos, branches, runs, statuses or {}, pulls or {}, remaining
        self.calls = []

    def __call__(self, method, path, token, body=None):
        self.calls.append((method, path))
        parts = path.split("?")[0].strip("/").split("/")
        if path == "/rate_limit":
            return {"resources": {"core": {"remaining": self.remaining}}}
        if path.startswith("/users/"):
            return self.repos
        if "/branches/" in path:
            value = self.branches[parts[2]]
            if isinstance(value, int):
                raise urllib.error.HTTPError(path, value, "err", {}, None)
            return value
        if "/check-runs?" in path:
            return {"check_runs": [{"name": n} for n in self.runs.get(parts[4], [])]}
        if "/status?" in path:
            return {"statuses": [{"context": c} for c in self.statuses.get(parts[4], [])]}
        if "/pulls?" in path:
            return [{"head": {"sha": s}} for s in self.pulls.get(parts[2], [])]
        if "/commits?" in path:
            return [{"sha": s} for s in ("s1", "s2", "s3")]
        raise AssertionError(path)


GOOD = {"s1": ["CI", *LINT]}


def test_required_contexts_merges_contexts_and_checks_and_ignores_unprotected():
    assert p.required_contexts(branch()) == ["CI", *LINT]
    assert p.required_contexts(branch(protected=False)) == []
    assert p.required_contexts({"protected": True}) == []
    assert p.enforces_checks(branch()) and not p.enforces_checks(branch(contexts=()))


def test_healthy_repo_costs_two_requests_and_has_no_problems():
    api = FakeApi([repo("A")], {"A": branch()}, GOOD)
    assert p.check_repo("me", repo("A"), None, api) == []
    assert len(api.calls) == 2


def test_unprotected_and_checkless_protection_are_reported():
    api = FakeApi([], {"A": branch(protected=False), "B": branch(contexts=())}, GOOD)
    assert [k for k, _ in p.check_repo("me", repo("A"), None, api)] == ["no protection"]
    assert [k for k, _ in p.check_repo("me", repo("B"), None, api)][0] == "no required checks"


def test_renamed_required_check_is_reported_after_looking_at_older_commits():
    api = FakeApi([], {"A": branch(contexts=("Old name", *LINT))}, {"s1": ["CI", *LINT], "s2": ["CI", *LINT]})
    out = p.check_repo("me", repo("A"), None, api)
    assert [k for k, _ in out] == ["renamed or missing check"] and "Old name" in out[0][1]


def test_check_seen_on_an_older_commit_a_status_or_a_pull_request_is_not_drift():
    for kw in ({"runs": {"s1": [*LINT], "s2": ["CI"]}}, {"runs": {"s1": [*LINT]}, "statuses": {"s3": ["CI"]}}, {"runs": {"s1": [*LINT]}, "pulls": {"A": ["pr1"]}}):
        runs = {**kw.pop("runs"), "pr1": ["CI"]} if "pulls" in kw else kw.pop("runs")
        api = FakeApi([], {"A": branch()}, runs, **kw)
        assert p.check_repo("me", repo("A"), None, api) == []


def test_lint_checks_must_report_but_a_repo_may_name_its_own_job():
    api = FakeApi([], {"A": branch(contexts=("CI",))}, {"s1": ["CI", "lint / zizmor"]})
    assert [d for _, d in p.check_repo("me", repo("A"), None, api)] == ["`lint / actionlint` does not report on `main`"]
    own = FakeApi([], {"A": branch(contexts=("actionlint / actionlint", "actionlint / zizmor"))}, {"s1": ["actionlint / actionlint", "actionlint / zizmor"]})
    assert p.check_repo("me", repo("A"), None, own) == []


def test_a_required_name_with_an_unexpanded_expression_is_reported_even_when_it_reports():
    # a skipped matrix job reports its raw name, so the check looks alive; once the matrix runs, the names differ and the pull request waits forever
    raw = "Python (server, ${{ matrix.variant }})"
    for runs in ({"s1": ["CI", raw, *LINT]}, {"s1": ["CI", "Python (server, slim)", *LINT]}):
        out = p.check_repo("me", repo("A"), None, FakeApi([], {"A": branch(contexts=("CI", raw, *LINT))}, runs))
        assert [k for k, _ in out] == ["unexpanded name"] and raw in out[0][1]


def test_only_the_repos_with_bot_commits_on_main_are_excepted():
    config = Path(__file__).resolve().parent.parent / "profile.config.json"
    assert p.load_exceptions(config) == {"pi0trdotsys", "ibetabot"}


def test_scan_skips_exceptions_archived_and_forks_and_collects_errors():
    repos = [repo("A"), repo("Bots"), repo("Old", archived=True), repo("Fork", fork=True), repo("Gone"), repo("Open")]
    api = FakeApi(repos, {"A": branch(), "Bots": 500, "Gone": 404, "Open": branch(protected=False)}, GOOD)
    rows, errors, expected, enforcing = p.scan("me", None, {"bots"}, api)
    assert [r[:2] for r in rows] == [("Open", "no protection")]
    assert errors == ["Gone: HTTP 404"] and expected == 3 and enforcing == 1  # Bots never requested; Gone is unknown, not counted
    assert not any("Bots" in path for _, path in api.calls)


def test_render_has_a_row_per_problem_and_no_long_dashes():
    text = p.render([("A", "no protection", "`main` is not protected")], "me", 3, 2)
    assert "2 of 3 public repos" in text and "| [A](https://github.com/me/A/settings/branches) | no protection |" in text
    assert "—" not in text and "–" not in text


def test_main_opens_updates_and_closes_one_issue(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "c.json"
    cfg.write_text(json.dumps({"protection_exceptions": ["Bots"]}))
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    posted = []

    class Api(FakeApi):
        def __call__(self, method, path, token, body=None):
            if "/issues" in path and path.startswith("/repos/me/me"):
                posted.append((method, path, body))
                return [] if method == "GET" else {"number": 5}
            return super().__call__(method, path, token, body)

    api = Api([repo("A"), repo("Bots")], {"A": branch(protected=False)}, GOOD)
    assert p.main(["--owner", "me", "--issue-repo", "me/me", "--config", str(cfg)], api) == 0
    create = next(x for x in posted if x[0] == "POST")
    assert create[2]["title"] == "Branch protection drift" and "no protection" in create[2]["body"]
    api = Api([repo("A")], {"A": branch()}, GOOD)
    assert p.main(["--owner", "me", "--issue-repo", "me/me", "--config", str(cfg)], api) == 0
    assert "green, no issue open" in capsys.readouterr().out


def test_main_leaves_the_issue_alone_on_low_budget_or_unreadable_repos(tmp_path, monkeypatch, capsys):
    cfg = tmp_path / "c.json"
    cfg.write_text("{}")
    low = FakeApi([repo("A")], {"A": branch(protected=False)}, GOOD, remaining=10)
    assert p.main(["--owner", "me", "--config", str(cfg)], low) == 0
    assert not any("/branches/" in path for _, path in low.calls) and "budget is low" in capsys.readouterr().out
    broken = FakeApi([repo("A")], {"A": 500}, GOOD)
    assert p.main(["--owner", "me", "--config", str(cfg)], broken) == 0
    assert not any(m != "GET" for m, _ in broken.calls) and "leaving the issue" in capsys.readouterr().out


# ── the protection tile in img/security.svg ─────────────────────────────────
class Cache:
    def __init__(self):
        self.store = {}

    def get(self, ns, key, stamp):
        return self.store.get((ns, key, stamp), MISS)

    def put(self, ns, key, stamp, value):
        self.store[(ns, key, stamp)] = value


def test_scan_protection_caches_per_day_and_leaves_unknown_as_none():
    import datetime
    calls = []

    class Fake(Api):
        def try_get(self, path, default=None):
            calls.append(path)
            return {"protected": True, "protection": {"required_status_checks": {"contexts": ["CI"]}}} if "Good" in path else None

    api, cache, day = Fake(None), Cache(), datetime.date(2026, 12, 11)
    assert b.scan_protection("me", repo("Good"), api, cache, day) is True
    assert b.scan_protection("me", repo("Good"), api, cache, day) is True and len(calls) == 1
    assert b.scan_protection("me", repo("Good"), api, cache, day + datetime.timedelta(days=1)) is True and len(calls) == 2
    assert b.scan_protection("me", repo("Down"), api, cache, day) is None


def test_scan_protection_asks_again_the_same_day_until_the_checks_are_required(tmp_path):
    import datetime
    from ghapi import KeyedCache
    calls, answer = [], {"now": {"protected": False}}

    class Fake(Api):
        def try_get(self, path, default=None):
            calls.append(path)
            return answer["now"]

    cache, day = KeyedCache(tmp_path / "c.json"), datetime.date(2026, 12, 11)
    scan = lambda lite=False: b.scan_protection("me", repo("Late"), Fake(None, lite=lite), cache, day)  # noqa: E731
    assert scan() is False
    assert scan(lite=True) is False and len(calls) == 1  # a pull request run sends no request: it shows the last answer
    answer["now"] = None  # an unreadable repo is not remembered either
    assert scan() is None and len(calls) == 2
    answer["now"] = {"protected": True, "protection": {"required_status_checks": {"contexts": ["CI"]}}}
    assert scan() is True and len(calls) == 3
    assert scan() is True and len(calls) == 3  # a yes lasts for the rest of the day


def test_security_tile_shows_the_protection_count_only_when_every_repo_answered():
    sec = {"Alpha": {"dependabot": True, "codeql": True, "workflows": 1, "uses": 1, "pinned": 1}}
    outputs = [{"lang": lang, "security": f"img/sec-{lang}.svg"} for lang in ("en", "pl")]
    cfg = {**mk.CONFIG, "outputs": outputs}
    full = b.art_files(cfg, mk.make_data(security=sec, protection={"Alpha": True, "Beta": False}), Path("."), {}, mk.TODAY)
    assert "1/2" in full["img/sec-en.svg"] and "required checks" in full["img/sec-en.svg"] and "wymaganym</text>" in full["img/sec-pl.svg"]
    partial = b.art_files(cfg, mk.make_data(security=sec, protection={"Alpha": True, "Beta": None}), Path("."), {}, mk.TODAY)
    assert "required checks" not in partial["img/sec-en.svg"]
    absent = b.art_files(cfg, mk.make_data(security=sec), Path("."), {}, mk.TODAY)
    assert "required checks" not in absent["img/sec-en.svg"]
    for svg in (*full.values(), *partial.values()):
        assert "—" not in svg and "–" not in svg
