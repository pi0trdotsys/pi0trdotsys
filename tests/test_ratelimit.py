"""Rate-limit guard and request budget of the README builders (mocked HTTP, no network)."""

import io
import json
import sys
import urllib.error
from datetime import date, datetime, timezone
from email.message import Message
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_readme as b  # noqa: E402
import ghapi  # noqa: E402


class Resp(io.BytesIO):
    def __init__(self, payload, headers=None):
        super().__init__(payload if isinstance(payload, bytes) else json.dumps(payload).encode())
        self.headers = headers or {}

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def http_error(code, headers=None, body=""):
    msg = Message()
    for k, v in (headers or {}).items():
        msg[k] = str(v)
    return urllib.error.HTTPError("https://api.github.com/x", code, "err", msg, io.BytesIO(body.encode()))


class Server:
    """A scripted api.github.com: routes maps a path prefix to a payload, an HTTPError to raise, or a callable."""

    def __init__(self, routes=None, remaining=4000):
        self.routes, self.calls, self.remaining, self.rate_limit_calls = routes or {}, [], remaining, 0

    def __call__(self, req, timeout=None):
        url = req.full_url
        if not url.startswith(ghapi.API):
            raise urllib.error.URLError("offline")
        path = url[len(ghapi.API):]
        if path == "/rate_limit":
            self.rate_limit_calls += 1
            return Resp({"resources": {"core": {"remaining": self.remaining}}})
        self.calls.append(path)
        for prefix, answer in self.routes.items():
            if path.startswith(prefix):
                if callable(answer):
                    answer = answer(path)
                if isinstance(answer, Exception):
                    raise answer
                if path.startswith("/search/"):
                    return Resp(answer, {"X-RateLimit-Resource": "search", "X-RateLimit-Limit": "30", "X-RateLimit-Remaining": "29"})
                return Resp(answer, {"X-RateLimit-Resource": "core", "X-RateLimit-Remaining": str(self.remaining)})
        return Resp({}, {"X-RateLimit-Remaining": str(self.remaining)})


@pytest.fixture
def serve(monkeypatch):
    def install(server):
        monkeypatch.setattr(ghapi.urllib.request, "urlopen", server)
        return server
    return install


# ── detection ───────────────────────────────────────────────────────────────
def test_is_rate_limit_recognises_primary_and_secondary_limits():
    assert ghapi.is_rate_limit(403, {"X-RateLimit-Remaining": "0"})
    assert ghapi.is_rate_limit(403, {"Retry-After": "60"})
    assert ghapi.is_rate_limit(403, {}, '{"message": "API rate limit exceeded for installation"}')
    assert ghapi.is_rate_limit(403, {}, "You have exceeded a secondary rate limit")
    assert ghapi.is_rate_limit(429, {})
    assert not ghapi.is_rate_limit(403, {"X-RateLimit-Remaining": "4000"}, "Resource not accessible by integration")
    assert not ghapi.is_rate_limit(404, {"X-RateLimit-Remaining": "0"})


def test_403_with_no_budget_stops_the_client_and_sends_no_more_requests(serve):
    server = serve(Server({"/repos/me/a": http_error(403, {"X-RateLimit-Remaining": "0"}, "API rate limit exceeded")}))
    api = ghapi.Api("t")
    with pytest.raises(ghapi.RateLimited):
        api.get("/repos/me/a/releases")
    with pytest.raises(ghapi.RateLimited):
        api.try_get("/repos/me/b/releases", [])  # a rate limit is never swallowed as "no data"
    with pytest.raises(ghapi.RateLimited):
        api.get_raw("/repos/me/c/contents/x")
    assert server.calls == ["/repos/me/a/releases"]  # the later calls never left the process
    assert api.requests == 1 and api.limited


def test_permission_403_is_a_failure_not_a_rate_limit(serve):
    serve(Server({"/repos/me/a": http_error(403, {"X-RateLimit-Remaining": "3999"}, "Resource not accessible by integration")}))
    api = ghapi.Api("t")
    assert api.try_get("/repos/me/a/x", "dflt") == "dflt"
    assert api.failures == 1 and not api.limited


def test_not_found_is_an_answer_not_a_failure(serve):
    serve(Server({"/repos/me/a": http_error(404)}))
    api = ghapi.Api("t")
    assert api.get_raw("/repos/me/a/contents/x") is None
    assert api.try_get("/repos/me/a/other", None) is None
    assert api.failures == 0 and not api.limited


def test_short_retry_after_is_waited_out_once(serve):
    attempts = []

    def flaky(path):
        attempts.append(path)
        return http_error(403, {"Retry-After": "2"}) if len(attempts) == 1 else {"ok": True}

    serve(Server({"/repos/me/a": flaky}))
    slept = []
    api = ghapi.Api("t", sleep=slept.append)
    assert api.get("/repos/me/a/x") == {"ok": True}
    assert slept == [2.0] and not api.limited


def test_long_retry_after_ends_the_run(serve):
    serve(Server({"/repos/me/a": http_error(403, {"Retry-After": "300"})}))
    api = ghapi.Api("t", sleep=lambda s: pytest.fail("must not wait five minutes"))
    with pytest.raises(ghapi.RateLimited):
        api.get("/repos/me/a/x")


def test_reserve_stops_the_client_before_the_budget_is_gone(serve):
    server = serve(Server({"/repos/me/a": {"ok": 1}}, remaining=60))  # below MIN_REMAINING after the first answer
    api = ghapi.Api("t")
    assert api.get("/repos/me/a/x") == {"ok": 1}  # that answer is fine ...
    with pytest.raises(ghapi.RateLimited):  # ... the next call is not sent
        api.get("/repos/me/a/y")
    assert len(server.calls) == 1


def test_counter_and_summary(serve):
    serve(Server({"/repos/me/a": {"ok": 1}}))
    api = ghapi.Api("t")
    api.get("/repos/me/a/x")
    api.get("/repos/me/a/x")  # memory cache: no request
    api.get("/repos/me/a/y")
    assert api.requests == 2
    assert api.summary().startswith("API requests: 2 (0 failed")


def test_failure_ratio_tolerates_a_few_flaky_calls():
    api = ghapi.Api("t")
    api.requests, api.failures = 600, 2
    assert not api.too_many_failures()
    api.failures = 10  # 1.7 percent
    assert not api.too_many_failures()
    api.failures = 40  # 6.7 percent
    assert api.too_many_failures() and "40 of 600" in api.degraded_reason()
    api.requests, api.failures = 10, 2  # tiny runs: fewer than MAX_FAILURES always pass
    assert not api.too_many_failures()


# ── cache ───────────────────────────────────────────────────────────────────
def test_cached_skips_the_fetch_while_the_stamp_is_unchanged(tmp_path):
    api, cache, calls = ghapi.Api("t"), ghapi.KeyedCache(tmp_path / "c.json"), []
    fetch = lambda: calls.append(1) or {"v": len(calls)}  # noqa: E731
    assert api.cached(cache, "ns", "r", "2026-12-01", fetch) == {"v": 1}
    assert api.cached(cache, "ns", "r", "2026-12-01", fetch) == {"v": 1}
    assert api.cached(cache, "ns", "r", "2026-12-02", fetch) == {"v": 2}  # pushed since: refetched
    assert len(calls) == 2


def test_cached_never_stores_an_answer_made_while_requests_failed(tmp_path):
    api, cache = ghapi.Api("t"), ghapi.KeyedCache(tmp_path / "c.json")

    def flaky():
        api.failures += 1
        return "degraded"

    assert api.cached(cache, "ns", "r", "s1", flaky) == "degraded"
    assert api.cached(cache, "ns", "r", "s1", lambda: "good") == "good"


def test_lite_run_reads_the_cache_but_never_fetches_a_miss(tmp_path):
    cache = ghapi.KeyedCache(tmp_path / "c.json")
    cache.put("ns", "hit", "s", [1])
    api = ghapi.Api("t", lite=True)
    boom = lambda: pytest.fail("a lite run must not fetch slow data")  # noqa: E731
    assert api.cached(cache, "ns", "hit", "s", boom) == [1]
    assert api.cached(cache, "ns", "miss", "s", boom, "default") == "default"


def test_cache_file_round_trip_prune_and_no_rewrite(tmp_path):
    path = tmp_path / "data" / "c.json"
    cache = ghapi.KeyedCache(path)
    cache.put("ns", "a", "s", {"x": 1})
    cache.put("ns", "gone", "s", {"x": 2})
    assert cache.save() and path.exists()
    again = ghapi.KeyedCache(path)
    assert again.get("ns", "a", "s") == {"x": 1}
    assert again.get("ns", "a", "other") is ghapi.MISS
    assert again.get("ns", "gone", "s") == {"x": 2}
    assert not again.save()  # every entry was looked at and nothing changed: the file is not touched
    third = ghapi.KeyedCache(path)
    third.put("other", "z", "s", 1)
    third.get("ns", "a", "s")  # this run only looks at 'a' in namespace 'ns'
    assert third.save()
    final = json.loads(path.read_text(encoding="utf-8"))
    assert "gone" not in final["ns"] and "a" in final["ns"] and "z" in final["other"]  # unseen key dropped, new namespace kept
    fourth = ghapi.KeyedCache(path)
    fourth.get("ns", "a", "s")  # the 'other' namespace is not used by this run at all: kept as it is
    fourth.save()
    assert "z" in json.loads(path.read_text(encoding="utf-8"))["other"]


def test_corrupt_cache_file_is_ignored(tmp_path):
    path = tmp_path / "c.json"
    path.write_text("{nope", encoding="utf-8")
    assert ghapi.KeyedCache(path).get("ns", "a", "s") is ghapi.MISS


# ── the whole builder ───────────────────────────────────────────────────────
TEMPLATE = "intro v2\n<!-- FEATURED:START -->\nstale\n<!-- FEATURED:END -->\nmid\n<!-- LATEST:START -->\nstale\n<!-- LATEST:END -->\n"
GOOD = "intro v1\n<!-- FEATURED:START -->\nGOOD FEATURED\n<!-- FEATURED:END -->\nmid\n<!-- LATEST:START -->\nGOOD LATEST\n<!-- LATEST:END -->\n"
CONFIG = {
    "owner": "me", "profile_repo": "me", "exclude": [], "uncategorised_title": "New", "scorecard_column": False, "cards": False, "spotlight": False,
    "featured": [{"repo": "Alpha", "name": "Alpha App", "text": "does a thing", "stack": "Kotlin"}],
    "groups": [{"title": "Tools", "items": ["Beta"]}],
    "outputs": [{"lang": "en", "template": "README.tpl.md", "target": "README.md", "stats": "img/stats.svg"}],
}
REPOS = [{"name": n, "fork": False, "archived": False, "private": False, "pushed_at": "2026-12-10T10:00:00Z", "default_branch": "main"} for n in ("Alpha", "Beta", "Gamma")]
REL = [{"tag_name": "v1.0", "html_url": "https://x/r", "published_at": "2026-12-01T10:00:00Z", "draft": False, "prerelease": False, "assets": []}]
HISTORY = lambda day: json.dumps([{"date": day, "repos": 3, "ci_green": 100}])  # noqa: E731


def project(tmp_path, history_day=None):
    history_day = history_day or datetime.now(timezone.utc).date().isoformat()  # a fresh last good refresh
    (tmp_path / "profile.config.json").write_text(json.dumps(CONFIG), encoding="utf-8")
    (tmp_path / "README.tpl.md").write_text(TEMPLATE, encoding="utf-8")
    (tmp_path / "README.md").write_text(GOOD, encoding="utf-8")
    (tmp_path / "data").mkdir()
    (tmp_path / "data" / "history.json").write_text(HISTORY(history_day), encoding="utf-8")
    return tmp_path


def healthy_routes():
    return {"/users/me/repos": REPOS, "/repos/me/Alpha/releases": REL, "/repos/me/Beta/releases": REL, "/repos/me/Gamma/releases": []}


@pytest.fixture
def cli(monkeypatch):
    def run(root, *args, event=""):
        monkeypatch.setattr(sys, "argv", ["build_readme.py", "--root", str(root), *args])
        monkeypatch.setenv("GITHUB_EVENT_NAME", event)
        monkeypatch.setenv("GITHUB_TOKEN", "t")
        return b.main()
    return run


def test_rate_limit_mid_run_keeps_the_generated_sections(tmp_path, serve, cli, capsys):
    root = project(tmp_path)
    routes = {**healthy_routes(), "/repos/me/Beta/releases": http_error(403, {"X-RateLimit-Remaining": "0"}, "API rate limit exceeded")}
    server = serve(Server(routes))
    assert cli(root) == 0  # one starved run is not a failure
    text = (root / "README.md").read_text(encoding="utf-8")
    assert "GOOD FEATURED" in text and "GOOD LATEST" in text  # data sections: untouched
    assert text.startswith("intro v2")  # hand-written template text still follows the template
    assert "kept as they are" in capsys.readouterr().out
    assert not (root / "data" / "api-cache.json").exists()  # nothing half-baked is cached
    before = len(server.calls)
    assert before < 12  # it stopped at the 403 instead of working through every repo


def test_too_little_budget_at_the_start_sends_no_data_requests(tmp_path, serve, cli):
    root = project(tmp_path)
    server = serve(Server(healthy_routes(), remaining=40))
    assert cli(root) == 0
    assert server.calls == [] and server.rate_limit_calls == 1
    assert "GOOD FEATURED" in (root / "README.md").read_text(encoding="utf-8")


def test_many_failed_requests_do_not_overwrite_the_readme(tmp_path, serve, cli, capsys):
    root = project(tmp_path)
    routes = {**healthy_routes(), "/repos/me": http_error(403, {"X-RateLimit-Remaining": "3000"}, "Resource not accessible"), "/users/me/repos": REPOS}
    serve(Server(routes))
    assert cli(root) == 0
    assert "GOOD LATEST" in (root / "README.md").read_text(encoding="utf-8")
    assert "API requests failed" in capsys.readouterr().out


def test_a_degraded_run_fails_once_the_last_good_refresh_is_two_days_old(tmp_path, serve, cli, capsys):
    root = project(tmp_path, history_day="2020-01-01")  # long ago
    serve(Server(healthy_routes(), remaining=10))
    assert cli(root) == 1
    assert "::error::" in capsys.readouterr().out
    assert "GOOD FEATURED" in (root / "README.md").read_text(encoding="utf-8")  # still not overwritten


def test_failed_repo_list_keeps_the_readme_too(tmp_path, serve, cli):
    root = project(tmp_path)
    serve(Server({"/users/me/repos": http_error(500)}))
    assert cli(root) == 0
    assert "GOOD FEATURED" in (root / "README.md").read_text(encoding="utf-8")


def test_a_few_flaky_calls_still_build_normally(tmp_path, serve, cli):
    root = project(tmp_path)
    routes = {**healthy_routes(), "/repos/me/Gamma/languages": http_error(500)}  # one flaky call, far below the threshold
    serve(Server(routes))
    assert cli(root) == 0
    text = (root / "README.md").read_text(encoding="utf-8")
    assert "GOOD FEATURED" not in text and "Alpha App" in text


def test_normal_path_is_identical_cold_and_warm_and_the_warm_run_is_cheaper(tmp_path, serve, cli, capsys):
    wf = {"workflows": [{"path": ".github/workflows/ci.yml", "name": "CI", "state": "active"}]}
    tree = {"tree": [{"path": ".github/workflows/ci.yml", "type": "blob"}, {"path": ".github/dependabot.yml", "type": "blob"}]}
    routes = {**healthy_routes(), "/repos/me/Alpha/actions/workflows": wf,
              "/repos/me/Alpha/git/trees": tree, "/repos/me/Beta/git/trees": tree, "/repos/me/Gamma/git/trees": tree,
              "/repos/me/Alpha/languages": {"Kotlin": 10}, "/repos/me/Beta/languages": {"Python": 5}}
    server = serve(Server(routes))
    root = project(tmp_path)
    assert cli(root) == 0
    cold_calls = len(server.calls)
    cold = (root / "README.md").read_text(encoding="utf-8")
    assert "GOOD FEATURED" not in cold and (root / "data" / "api-cache.json").exists()
    assert f"API requests: {cold_calls} " in capsys.readouterr().out

    (root / "README.md").write_text(GOOD, encoding="utf-8")
    server.calls.clear()
    assert cli(root) == 0
    assert (root / "README.md").read_text(encoding="utf-8") == cold  # same output with a warm cache
    warm = set(server.calls)
    assert len(server.calls) < cold_calls
    assert not any("/git/trees" in p or "/contents/" in p or "/languages" in p or "/commits" in p for p in warm)  # slow data came from the cache


def test_pull_request_run_is_lite_and_writes_nothing_to_the_cache(tmp_path, serve, cli):
    root = project(tmp_path)
    server = serve(Server(healthy_routes()))
    assert cli(root, event="pull_request") == 0
    assert not any("/git/trees" in p or "/contents/" in p or "/languages" in p or "/commits" in p or "/search/" in p for p in server.calls)
    assert not (root / "data" / "api-cache.json").exists()
    assert not any(p.startswith("/repos/me/Gamma/") for p in server.calls)  # only the featured repo gets live calls
    assert len(server.calls) < 8


def test_keep_generated_sections_takes_blocks_from_the_existing_file():
    assert b.keep_generated_sections(TEMPLATE, GOOD) == GOOD.replace("intro v1", "intro v2")
    assert b.keep_generated_sections("x\n", GOOD) == "x\n"  # no markers in the template: nothing to copy
    new_block = TEMPLATE + "<!-- NOW:START -->\nn\n<!-- NOW:END -->\n"
    assert b.keep_generated_sections(new_block, GOOD).endswith("<!-- NOW:START -->\nn\n<!-- NOW:END -->\n")  # a block the old file lacks keeps the template's text


# ── search is a separate bucket (30 a minute) ───────────────────────────────
def test_a_search_answer_does_not_feed_the_core_reserve(serve):
    server = serve(Server({"/search/issues": {"total_count": 3}, "/repos/me/a": {"ok": 1}}, remaining=4900))
    api = ghapi.Api("t")
    assert api.get("/search/issues?q=x")["total_count"] == 3  # X-RateLimit-Remaining: 29 of 30, resource=search
    assert api.get("/repos/me/a/x") == {"ok": 1}  # not stopped by "29 < 100"
    assert not api.limited and api.remaining == 4900 and api.resource_remaining["search"] == 29
    assert api.degraded_reason() is None and len(server.calls) == 2


def test_resource_header_wins_over_the_path():
    assert ghapi.resource_of("/repos/a", {"X-RateLimit-Resource": "search"}) == "search"
    assert ghapi.resource_of("/search/issues", {"X-RateLimit-Resource": "core"}) == "core"
    assert ghapi.resource_of("/repos/a", {"X-RateLimit-Resource": "integration_installation"}) == "core"
    assert ghapi.resource_of("/search/issues") == "search" and ghapi.resource_of("/repos/a") == "core"


def test_search_rate_limit_is_waited_out_once_then_degrades_only_search(serve):
    attempts = []

    def dry(path):
        attempts.append(path)
        return http_error(403, {"X-RateLimit-Resource": "search", "X-RateLimit-Remaining": "0", "Retry-After": "5"}, "rate limit")

    server = serve(Server({"/search/issues": dry, "/repos/me/a": {"ok": 1}}))
    slept = []
    api = ghapi.Api("t", sleep=slept.append)
    assert api.try_get("/search/issues?q=1", "dflt") == "dflt"
    assert slept == [5.0] and len(attempts) == 2  # one retry after Retry-After
    assert api.try_get("/search/issues?q=2", "dflt") == "dflt"
    assert len(attempts) == 2  # search is marked dry: no more search requests
    assert api.get("/repos/me/a/x") == {"ok": 1}  # core still works
    assert not api.limited and "search" in api.resource_limited


def test_search_reset_header_is_used_when_there_is_no_retry_after(serve):
    serve(Server({"/search/issues": http_error(403, {"X-RateLimit-Resource": "search", "X-RateLimit-Remaining": "0", "X-RateLimit-Reset": "1010"}, "")}))
    slept = []
    api = ghapi.Api("t", sleep=slept.append, clock=lambda: 1000.0)
    assert api.try_get("/search/issues?q=1", None) is None
    assert slept == [11.0]


def test_startup_check_reads_the_core_bucket(monkeypatch):
    payload = {"resources": {"core": {"remaining": 4900, "limit": 5000}, "search": {"remaining": 29, "limit": 30}}}
    monkeypatch.setattr(ghapi.urllib.request, "urlopen", lambda req, timeout=None: Resp(payload))
    assert ghapi.Api("t").rate_limit_remaining() == 4900


def test_full_run_with_search_at_29_of_30_is_not_degraded(tmp_path, serve, cli):
    root = project(tmp_path)
    serve(Server({**healthy_routes(), "/search/issues": {"total_count": 2, "items": []}}, remaining=4900))
    assert cli(root) == 0
    assert "GOOD FEATURED" not in (root / "README.md").read_text(encoding="utf-8")  # it really built


def test_exhausted_search_keeps_contrib_and_the_search_tiles_but_the_rest_builds(tmp_path, serve, cli, capsys):
    root = project(tmp_path)
    (root / "README.tpl.md").write_text(TEMPLATE + "<!-- CONTRIB:START -->\nx\n<!-- CONTRIB:END -->\n", encoding="utf-8")
    (root / "README.md").write_text(GOOD + "<!-- CONTRIB:START -->\nOLD CONTRIB\n<!-- CONTRIB:END -->\n", encoding="utf-8")
    dry = http_error(403, {"X-RateLimit-Resource": "search", "X-RateLimit-Remaining": "0", "Retry-After": "60"}, "rate limit")
    serve(Server({**healthy_routes(), "/search/issues": dry}, remaining=4900))
    assert cli(root) == 0
    text = (root / "README.md").read_text(encoding="utf-8")
    assert "OLD CONTRIB" in text  # the search-dependent block is kept
    assert "GOOD FEATURED" not in text and "Alpha App" in text  # everything else was rebuilt
    assert "search API rate limit reached" in capsys.readouterr().out
