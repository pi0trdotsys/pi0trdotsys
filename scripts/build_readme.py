#!/usr/bin/env python3
"""Build the profile README (English and Polish) from templates and profile.config.json.

Generated blocks inside a template (the markers stay in the output):
  <!-- LATEST:START -->   ... <!-- LATEST:END -->     the newest releases across the account
  <!-- SHOTS:START -->    ... <!-- SHOTS:END -->      a strip of app screenshots taken from the repos
  <!-- CARDS:START -->    ... <!-- CARDS:END -->      project cards (SVG per project) with release, download and CI links
  <!-- SPOTLIGHT:START --> ... <!-- SPOTLIGHT:END -->  project of the week, rotating by ISO week
  <!-- NOW:START -->      ... <!-- NOW:END -->        the newest commit of the five most recently worked-on repos
  <!-- CONTRIB:START -->  ... <!-- CONTRIB:END -->    merged pull requests to other people's repos (empty when none)
  <!-- FEATURED:START --> ... <!-- FEATURED:END -->   featured table: latest release, download, CI badge
  <!-- MORE:START -->     ... <!-- MORE:END -->       every other active repo, grouped

It also writes the stats card (img/stats*.svg), the activity chart, the project cards, the live terminal and the\ntyping tagline (see build_art.py).

Featured texts, groups and screenshots live in profile.config.json. A repo that is neither featured,
grouped nor excluded lands in the "uncategorised" group, so a new repo appears without a manual edit.

Standard library only. Set GITHUB_TOKEN to avoid the anonymous API rate limit.
Usage: python scripts/build_readme.py [--check] [--root DIR]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
import urllib.error
from concurrent.futures import ThreadPoolExecutor
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from xml.sax.saxutils import escape

import protection_drift
from ghapi import MISS, Api, KeyedCache, RateLimited, CACHE_FILE  # noqa: F401 - Api is re-exported for callers and tests


LABELS = {
    "en": {
        "project": "Project", "what": "What it is", "stack": "Stack", "latest": "Latest", "ci": "CI", "scorecard": "Scorecard", "scorecard_tip": "OpenSSF Scorecard",
        "stats_title": "Languages by code size", "other": "Other", "shots": "Screenshots", "updated": "updated", "no_release": "no release", "contrib": "Open-source contributions", "activity": "Commits and releases, last 12 months", "commits": "commits", "releases": "releases",
        "repos": "public repos", "with_ci": "with CI", "with_releases": "with releases", "with_license": "with a license",
        "ci_title": "CI health, last 30 days", "ci_green": "green runs on main", "ci_median": "median build time", "ci_runs": "runs analysed", "ci_red": "repos red right now", "ci_dependabot": "open Dependabot PRs", "infra": "How it ships",
        "dora_title": "Delivery, last 90 days", "dora_releases": "stable releases per month", "dora_pre": "pre-releases per month", "dora_pr": "median PR open to merge", "dora_prs": "PRs merged", "dora_fail": "failed runs on main (30 d)",
        "sec_title": "Supply-chain posture", "sec_dependabot": "repos with Dependabot", "sec_codeql": "repos with CodeQL", "sec_pinned": "repos with pinned actions", "sec_license": "repos with a license", "sec_protected": "repos with required checks",
        "trend_title": "Trend over time", "trend_supply": "supply-chain coverage", "trend_ci": "green runs on main", "trend_empty": "Collecting data, check back in a few days.", "trend_note": "dashed = reconstructed from run history",
        "trend_desc": "Line chart of supply-chain coverage and the share of green CI runs over time.",
        "up_up": "up", "up_down": "down", "up_unknown": "no data", "up_avail": "{pct}% available over 30 days", "up_days": "{n} days of data collected", "up_day": "{n} day of data collected",
        "up_under": "under {t}", "up_over": "over {t}", "hl_note": "Dot: green = up, red = down, grey = no data. The 30-day percentage appears after 7 days of data.",
        "hl_title": "Self-hosted at home", "hl_summary": "{n} services on {where}, {m} public through Cloudflare tunnels", "hl_where_one": "one home server", "hl_where_host": "one {host} home server", "hl_where_many": "{k} machines", "hl_public": "public", "hl_private": "Private, not exposed to the internet", "hl_links": "Docs and clients",
        "hl_desc": "Services I run on my home server: public ones with a short description and live status, private ones by name only.",
    },
    "pl": {
        "project": "Projekt", "what": "Co to jest", "stack": "Stos", "latest": "Wersja", "ci": "CI", "scorecard": "Scorecard", "scorecard_tip": "OpenSSF Scorecard",
        "stats_title": "Języki wg wielkości kodu", "other": "Inne", "shots": "Zrzuty ekranu", "updated": "akt.", "no_release": "brak wydania", "contrib": "Wkład w cudze projekty", "activity": "Commity i wydania, ostatnie 12 miesięcy", "commits": "commitów", "releases": "wydań",
        "repos": "publicznych repo", "with_ci": "z CI", "with_releases": "z wydaniami", "with_license": "z licencją",
        "ci_title": "Kondycja CI, ostatnie 30 dni", "ci_green": "zielonych przebiegów na main", "ci_median": "mediana czasu builda", "ci_runs": "przeanalizowanych przebiegów", "ci_red": "repo czerwonych teraz", "ci_dependabot": "otwartych PR od Dependabota", "infra": "Jak to jest dostarczane",
        "dora_title": "Dostarczanie, ostatnie 90 dni", "dora_releases": "stabilnych wydań na miesiąc", "dora_pre": "pre-release'ów na miesiąc", "dora_pr": "mediana od otwarcia PR do merge", "dora_prs": "zmergowanych PR", "dora_fail": "nieudanych przebiegów na main (30 d)",
        "sec_title": "Bezpieczeństwo łańcucha dostaw", "sec_dependabot": "repo z Dependabotem", "sec_codeql": "repo z CodeQL", "sec_pinned": "repo z przypiętymi akcjami", "sec_license": "repo z licencją", "sec_protected": "repo z wymaganym CI",
        "trend_title": "Trend w czasie", "trend_supply": "pokrycie łańcucha dostaw", "trend_ci": "zielone przebiegi na main", "trend_empty": "Zbieram dane, zajrzyj za kilka dni.", "trend_note": "linia przerywana = odtworzone z historii przebiegów",
        "trend_desc": "Wykres liniowy pokrycia łańcucha dostaw i odsetka zielonych przebiegów CI w czasie.",
        "up_up": "działa", "up_down": "nie działa", "up_unknown": "brak danych", "up_avail": "{pct}% dostępności przez 30 dni", "up_days": "{n} dni zbierania danych", "up_day": "{n} dzień zbierania danych",
        "up_under": "poniżej {t}", "up_over": "ponad {t}", "hl_note": "Kropka: zielona = działa, czerwona = nie działa, szara = brak danych. Procent z 30 dni po 7 dniach danych.",
        "hl_title": "Hostuję u siebie w domu", "hl_summary": "{n} usług na {where}, {m} publicznych przez tunele Cloudflare", "hl_where_one": "jednym serwerze domowym", "hl_where_host": "jednym serwerze domowym {host}", "hl_where_many": "{k} maszynach", "hl_public": "publiczna", "hl_private": "Prywatne, niewystawione do internetu", "hl_links": "Dokumentacja i klienci",
        "hl_desc": "Usługi, które uruchamiam na domowym serwerze: publiczne z krótkim opisem i bieżącym statusem, prywatne tylko z nazwy.",
    },
}
LANG_COLORS = ["#fabd2f", "#b8bb26", "#fe8019", "#83a598", "#d3869b", "#8ec07c", "#d79921"]


# ── GitHub API ──────────────────────────────────────────────────────────────
def fetch_repos(owner: str, api: Api) -> list[dict]:
    repos, page = [], 1
    while True:
        batch = api.get(f"/users/{owner}/repos?per_page=100&type=owner&page={page}")
        repos += batch
        if len(batch) < 100:
            return repos
        page += 1


SCORECARD_API = "https://api.securityscorecards.dev/projects/github.com"
SCORECARD_VIEWER = "https://scorecard.dev/viewer/?uri=github.com"


def parse_scorecard(payload) -> float | None:
    """The 0-10 score from a Scorecard API answer, None for anything that is not a usable score."""
    score = payload.get("score") if isinstance(payload, dict) else None
    if isinstance(score, bool) or not isinstance(score, (int, float)) or not 0 <= score <= 10:
        return None
    return float(score)


def fetch_scorecard(owner: str, repo: str, timeout: float = 15, commit: str = "") -> float | None:
    """Public Scorecard API, no token. 404 (not scanned yet), timeouts and bad JSON all mean 'no score': never fails the build."""
    query = f"?commit={commit}" if commit else ""
    req = urllib.request.Request(f"{SCORECARD_API}/{owner}/{repo}{query}", headers={"Accept": "application/json", "User-Agent": "profile-readme-builder"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return parse_scorecard(json.load(resp))
    except urllib.error.HTTPError as exc:
        if exc.code != 404:
            print(f"::warning::scorecard {repo}: {exc}", file=sys.stderr)
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        print(f"::warning::scorecard {repo}: {exc}", file=sys.stderr)
    return None


def latest_scorecard(owner: str, repo: str, branch: str, api: Api, cache: KeyedCache | None) -> float | None:
    """The newest published score.

    Without a commit the API answers 404 until the newest commit of the default branch has been scanned. This profile
    gets a generated commit every hour that nobody scans, so ask for the last scanned commit next, then reuse the last known score."""
    score = fetch_scorecard(owner, repo)
    if score is None and not api.lite:
        found = api.try_get(f"/repos/{owner}/{repo}/actions/workflows/scorecard.yml/runs?branch={branch}&status=success&per_page=1") or {}
        for run in found.get("workflow_runs", [])[:1]:
            score = fetch_scorecard(owner, repo, commit=run["head_sha"])
    if cache is None:
        return score
    if score is None:
        known = cache.get("scorecard", repo, "last")
        return None if known is MISS else known
    cache.put("scorecard", repo, "last", score)
    return score


def scorecard_cell(owner: str, repo: str, score: float | None, lang: str = "en") -> str:
    if score is None:  # no score yet: a dash, never a broken image
        return "-"
    return f"[{score:.1f}]({SCORECARD_VIEWER}/{owner}/{repo} \"{LABELS[lang]['scorecard_tip']}\")"


# ── data model ──────────────────────────────────────────────────────────────
@dataclass
class Data:
    repos: list[dict]
    workflows: dict[str, str | None] = field(default_factory=dict)   # repo -> CI workflow file
    releases: dict[str, dict | None] = field(default_factory=dict)   # repo -> latest release summary
    languages: dict[str, dict[str, int]] = field(default_factory=dict)
    images: set[tuple[str, str]] = field(default_factory=set)        # (repo, path) that exist
    commits: list[dict] = field(default_factory=list)                # my newest commits per repo (last year): date, repo, sha, msg
    commit_dates: list[str] | None = None                            # dates of all my commits in the last year (None: take them from commits)
    release_dates: list[str] = field(default_factory=list)           # publish dates of all releases in the last year
    prerelease_dates: list[str] = field(default_factory=list)        # the subset of release_dates that are pre-releases
    thumbs: dict[str, str] = field(default_factory=dict)             # repo -> fresh thumbnail path (config featured[].image)
    contribs: list[dict] = field(default_factory=list)               # merged PRs to other people's repos
    ci_runs: dict[str, list[dict]] = field(default_factory=dict)     # repo -> finished default-branch CI runs of the last 30 days, newest first: ok, secs
    dependabot_open: int = 0                                         # open Dependabot PRs across my repos
    search_ok: bool = True                                           # False when the search API ran dry: dependabot_open, pr_hours and contribs are then unknown
    pr_hours: list[float] = field(default_factory=list)              # open-to-merge time in hours of my PRs merged in the last 90 days
    security: dict[str, dict] = field(default_factory=dict)          # repo -> dependabot, codeql, workflows, uses, pinned
    protection: dict[str, bool | None] = field(default_factory=dict)  # repo -> default branch enforces required status checks (None: unknown); excepted repos are left out
    scorecards: dict[str, float | None] = field(default_factory=dict)  # repo -> OpenSSF Scorecard score (0-10), None when not published yet
    own_scorecard: float | None = None  # score of the profile repository itself


NOT_CI = re.compile(r"dependabot|release|deploy|pages|crowdin|validate|nightly|daily", re.I)
LOOKS_LIKE_CI = re.compile(r"\b(ci|tests?|build|check)\b", re.I)


def pick_ci_workflow(workflows: list[dict]) -> str | None:
    """File name of the workflow that best represents CI, or None. Never falls back to an arbitrary workflow."""
    active = [w for w in workflows if w.get("state") == "active" and not w["path"].startswith("dynamic/")]
    for w in active:
        if Path(w["path"]).name.lower() in ("ci.yml", "ci.yaml") or w["name"].strip().lower() == "ci":
            return Path(w["path"]).name
    for w in active:
        stem = Path(w["path"]).stem
        if not NOT_CI.search(w["name"]) and not NOT_CI.search(stem) and (LOOKS_LIKE_CI.search(w["name"]) or LOOKS_LIKE_CI.search(stem)):
            return Path(w["path"]).name
    return None


def summarize_release(releases: list[dict]) -> dict | None:
    for rel in releases:
        if rel.get("draft"):
            continue
        return {
            "tag": rel["tag_name"],
            "url": rel["html_url"],
            "published": (rel.get("published_at") or rel.get("created_at") or "")[:10],
            "assets": [{"name": a["name"], "url": a["browser_download_url"]} for a in rel.get("assets", [])],
        }
    return None


def pick_asset(assets: list[dict], pattern: str | None = None) -> dict | None:
    """The download to offer: explicit pattern, else a release APK, else any APK, else a ZIP."""
    if pattern:
        return next((a for a in assets if re.search(pattern, a["name"])), None)
    apks = [a for a in assets if a["name"].lower().endswith(".apk")]
    for a in apks:
        n = a["name"].lower()
        if "release" in n and "debug" not in n:
            return a
    if apks:
        return apks[0]
    return next((a for a in assets if a["name"].lower().endswith(".zip")), None)


def parse_day(value: str) -> date:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).date()


def is_stale_image(image_date: str, app_date: str, limit: int = 60) -> bool:
    """True when the app moved on more than `limit` days after the image was committed."""
    return (parse_day(app_date) - parse_day(image_date)).days > limit


def parse_runs(runs: list[dict]) -> list[dict]:
    """Keep finished runs that say something about health (not cancelled / skipped) with their duration in seconds."""
    out = []
    for run in runs:
        if run.get("conclusion") not in ("success", "failure", "timed_out"):
            continue
        try:
            secs = (datetime.fromisoformat(run["updated_at"].replace("Z", "+00:00")) - datetime.fromisoformat(run["run_started_at"].replace("Z", "+00:00"))).total_seconds()
        except (KeyError, ValueError, AttributeError):
            secs = 0.0
        item = {"ok": run["conclusion"] == "success", "secs": max(secs, 0.0)}
        if run.get("created_at"):
            item["day"] = str(run["created_at"])[:10]  # UTC day, feeds the history backfill
        out.append(item)
    return out


def ci_health(ci_runs: dict[str, list[dict]], dependabot_open: int) -> dict:
    allruns = [r for runs in ci_runs.values() for r in runs]
    secs = sorted(r["secs"] for r in allruns if r["secs"] > 0)
    return {
        "runs": len(allruns),
        "green": round(100 * sum(r["ok"] for r in allruns) / len(allruns)) if allruns else None,
        "median_secs": secs[len(secs) // 2] if secs else None,
        "red_now": sorted(name for name, runs in ci_runs.items() if runs and not runs[0]["ok"]),
        "dependabot": dependabot_open,
    }


def format_duration(secs: float | None) -> str:
    if not secs:
        return "-"
    return f"{int(secs // 60)}m {int(secs % 60):02d}s" if secs >= 60 else f"{int(secs)}s"


USES = re.compile(r"^\s*-?\s*uses:\s*([^\s#]+)", re.M)
FULL_SHA = re.compile(r"^[0-9a-f]{40}$")


def analyze_workflows(texts: list[str]) -> dict:
    """CodeQL present? How many remote `uses:` references are pinned to a full commit SHA?"""
    uses = pinned = 0
    for text in texts:
        for ref in USES.findall(text):
            if ref.startswith(("./", "docker://")) or "@" not in ref:
                continue
            uses += 1
            pinned += bool(FULL_SHA.match(ref.rsplit("@", 1)[1]))
    return {"codeql": any("github/codeql-action" in x for x in texts), "uses": uses, "pinned": pinned}


def scan_security(owner: str, repo: dict, api: Api, cache: KeyedCache | None = None) -> dict:
    """Dependabot/CodeQL/pinning facts of one repo. They only change with a push, so the answer is cached by pushed_at."""
    return api.cached(cache, "security", repo["name"], repo.get("pushed_at"), lambda: _scan_security(owner, repo, api), {"dependabot": False, "workflows": 0, "codeql": False, "uses": 0, "pinned": 0})


def _scan_security(owner: str, repo: dict, api: Api) -> dict:
    name = repo["name"]
    tree = api.try_get(f"/repos/{owner}/{name}/git/trees/{repo.get('default_branch', 'main')}?recursive=1", {"tree": []})
    paths = [x["path"] for x in tree.get("tree", []) if x.get("type") == "blob"]
    flows = [p for p in paths if p.startswith(".github/workflows/") and p.endswith((".yml", ".yaml"))]
    texts = [api.get_raw(f"/repos/{owner}/{name}/contents/{p}") or "" for p in flows]
    return {"dependabot": any(p in (".github/dependabot.yml", ".github/dependabot.yaml") for p in paths), "workflows": len(flows), **analyze_workflows(texts)}


def scan_protection(owner: str, repo: dict, api: Api, cache: KeyedCache | None, today: date) -> bool | None:
    """Does the default branch enforce required status checks? Public data (/branches/{b}), no admin token needed.

    Branch protection changes without a push, so the cache stamp is the UTC day. Only a yes is reused that day:
    a repo without required checks is asked again on every refresh, so the tile follows as soon as they are turned on."""
    def fetch():
        branch = api.try_get(f"/repos/{owner}/{repo['name']}/branches/{repo.get('default_branch', 'main')}")
        return None if branch is None else protection_drift.enforces_checks(branch)
    return api.cached(cache, "protection", repo["name"], today.isoformat(), fetch, None, reuse=lambda enforced: enforced is True)


def posture(security: dict[str, dict], repos: list[dict]) -> dict:
    n = len(security)
    with_flows = [s for s in security.values() if s["workflows"]]
    return {
        "repos": n,
        "dependabot": sum(s["dependabot"] for s in security.values()),
        "codeql": sum(s["codeql"] for s in security.values()),
        "pinned": sum(1 for s in with_flows if s["uses"] and s["pinned"] == s["uses"]),
        "with_flows": len(with_flows),
        "license": sum(1 for r in repos if r["name"] in security and r.get("license")),
    }


def delivery(release_dates: list[str], pr_hours: list[float], ci_runs: dict[str, list[dict]], today: date, prerelease_dates: list[str] | None = None) -> dict:
    cut = (today - timedelta(days=90)).isoformat()
    runs = [r for rs in ci_runs.values() for r in rs]
    hours = sorted(pr_hours)
    pre = sum(1 for d in (prerelease_dates or []) if d >= cut)
    return {
        "releases_per_month": round((sum(1 for d in release_dates if d >= cut) - pre) / 3, 1),  # stable only: automated pre-releases would drown the signal
        "prereleases_per_month": round(pre / 3, 1),
        "pr_median_hours": hours[len(hours) // 2] if hours else None,
        "prs": len(hours),
        "fail_pct": round(100 * sum(not r["ok"] for r in runs) / len(runs)) if runs else None,
    }


def format_hours(hours: float | None) -> str:
    if hours is None:
        return "-"
    if hours < 1:
        return f"{int(hours * 60)}m"
    return f"{hours:.1f}h" if hours < 48 else f"{hours / 24:.1f}d"


RECENT_COMMITS = 10  # full records kept per repo: enough to skip merge commits when picking the newest one


def my_commits(owner: str, name: str, since: str, api: Api) -> dict:
    """My commits in one repo since `since` (up to 300), in the compact form that is cached: commits per day
    (the activity chart only counts days) plus the newest few in full (the "now" list)."""
    out: list[dict] = []
    for page in (1, 2, 3):
        batch = api.try_get(f"/repos/{owner}/{name}/commits?author={owner}&since={since}&per_page=100&page={page}", [])
        out += [{"date": c["commit"]["author"]["date"], "repo": name, "sha": c["sha"], "msg": c["commit"]["message"].split("\n")[0]} for c in batch]
        if len(batch) < 100:
            break
    out.sort(key=lambda c: c["date"], reverse=True)
    days: dict[str, int] = {}
    for c in out:
        days[c["date"][:10]] = days.get(c["date"][:10], 0) + 1
    return {"recent": out[:RECENT_COMMITS], "days": days}


def image_commit_date(owner: str, item: dict, api: Api) -> str:
    """Committer date of the newest commit that touched a card thumbnail; "" when the file has no history."""
    hist = api.try_get(f"/repos/{owner}/{item['repo']}/commits?path={item['image']}&per_page=1", [])
    return hist[0]["commit"]["committer"]["date"] if hist else ""


def collect(config: dict, api: Api, today: date | None = None, cache: KeyedCache | None = None) -> Data:
    """Everything the README needs from the API. Raises RateLimited when the API stops answering (the caller keeps the old README).

    api.lite (pull request validation): slow data comes from the cache only, and releases/CI runs/searches are fetched
    for the featured repos only, so a burst of PRs cannot eat the budget of the scheduled run."""
    owner = config["owner"]
    today = today or datetime.now(timezone.utc).date()
    since = (today - timedelta(days=365)).isoformat() + "T00:00:00Z"
    repos = fetch_repos(owner, api)
    pushed = {r["name"]: r.get("pushed_at") for r in repos}
    exclude = excluded(config)
    data = Data(repos=repos)
    featured = {i["repo"] for i in config["featured"]}
    live = lambda name: not api.lite or name in featured  # noqa: E731 - volatile endpoints in a lite run
    for r in repos:
        if not is_listed(r, exclude):
            continue
        name, stamp = r["name"], r.get("pushed_at")
        data.workflows[name] = api.cached(cache, "ci_workflow", name, stamp, lambda: pick_ci_workflow(api.try_get(f"/repos/{owner}/{name}/actions/workflows", {"workflows": []}).get("workflows", [])))
        rels = api.try_get(f"/repos/{owner}/{name}/releases?per_page=100", []) if live(name) else []
        data.releases[name] = summarize_release(rels)
        year = [x for x in rels if not x.get("draft") and (x.get("published_at") or "") >= since]
        data.release_dates += [(x.get("published_at") or "")[:10] for x in year]
        data.prerelease_dates += [(x.get("published_at") or "")[:10] for x in year if x.get("prerelease")]
        data.languages[name] = api.cached(cache, "languages", name, stamp, lambda: api.try_get(f"/repos/{owner}/{name}/languages", {}), {})
        mine = api.cached(cache, "commits", name, stamp, lambda: my_commits(owner, name, since, api), {"recent": [], "days": {}})
        data.commits += [c for c in mine["recent"] if c["date"][:10] >= since[:10]]  # the cached answer may be older than the window
        data.commit_dates = (data.commit_dates or []) + [f"{day}T00:00:00Z" for day, n in sorted(mine["days"].items()) if day >= since[:10] for _ in range(n)]
    since30 = urllib.parse.quote((today - timedelta(days=30)).isoformat(), safe="")
    for r in repos:
        wf = data.workflows.get(r["name"])
        if wf and live(r["name"]):  # finished runs of the CI workflow on the default branch: health numbers must not depend on PR noise
            runs = api.try_get(f"/repos/{owner}/{r['name']}/actions/workflows/{wf}/runs?branch={r.get('default_branch', 'main')}&status=completed&created=%3E%3D{since30}&per_page=50", {}).get("workflow_runs", [])
            data.ci_runs[r["name"]] = parse_runs(runs)
    found_dep = {} if api.lite else api.try_get(f"/search/issues?q=is:pr+is:open+author:app/dependabot+user:{owner}&per_page=1", {})
    data.dependabot_open = int(found_dep.get("total_count", 0) or 0)
    since90 = urllib.parse.quote((today - timedelta(days=90)).isoformat(), safe="")
    for page in (1, 2, 3) if not api.lite else ():  # my merged PRs of the last 90 days: closed_at is the merge time for a merged PR
        found = api.try_get(f"/search/issues?q=author:{owner}+type:pr+is:merged+user:{owner}+merged:%3E%3D{since90}&per_page=100&page={page}", {"items": []})
        for i in found.get("items", []):
            try:
                opened = datetime.fromisoformat(i["created_at"].replace("Z", "+00:00"))
                merged = datetime.fromisoformat(i["closed_at"].replace("Z", "+00:00"))
                data.pr_hours.append(max((merged - opened).total_seconds() / 3600, 0.0))
            except (KeyError, ValueError, AttributeError):
                pass
        if len(found.get("items", [])) < 100:
            break
    listed = [r for r in repos if is_listed(r, exclude)]
    with ThreadPoolExecutor(max_workers=8) as pool:  # cold cache: about 350 small requests, parallel; with a warm cache none
        for r, result in zip(listed, pool.map(lambda r: scan_security(owner, r, api, cache), listed)):
            data.security[r["name"]] = result
    if "protection_exceptions" in config:  # the tile is opt-in: the exceptions list says which repos are expected to enforce checks
        exceptions = {x.lower() for x in config["protection_exceptions"]}
        expected = [r for r in listed if r["name"].lower() not in exceptions]
        with ThreadPoolExecutor(max_workers=8) as pool:
            data.protection = dict(zip([r["name"] for r in expected], pool.map(lambda r: scan_protection(owner, r, api, cache, today), expected)))
    for shot in [s for _, shots in screenshot_strips(config) for s in shots]:
        exists = api.cached(cache, "image_exists", f"{shot['repo']}/{shot['path']}", pushed.get(shot["repo"]), lambda: api.try_get(f"/repos/{owner}/{shot['repo']}/contents/{shot['path']}") is not None, True)
        if exists:
            data.images.add((shot["repo"], shot["path"]))
    for item in config["featured"]:  # card thumbnails: only images that are not far older than the app
        if not item.get("image"):
            continue
        hist_date = api.cached(cache, "image_commit", f"{item['repo']}/{item['image']}", pushed.get(item["repo"]), lambda: image_commit_date(owner, item, api), "")
        if not hist_date:
            print(f"::warning::thumbnail {item['repo']}/{item['image']} not found; card gets a placeholder", file=sys.stderr)
            continue
        rel = data.releases.get(item["repo"])
        app = rel["published"] if rel else next((r.get("pushed_at") for r in repos if r["name"] == item["repo"]), None)
        if app and is_stale_image(hist_date, app):
            print(f"::warning::thumbnail {item['repo']}/{item['image']} is older than the app; card gets a placeholder", file=sys.stderr)
            continue
        data.thumbs[item["repo"]] = item["image"]
    branches = {r["name"]: r.get("default_branch", "main") for r in repos}
    if config.get("scorecard_column", True):  # one request per featured repo to the public Scorecard API
        names = [i["repo"] for i in config["featured"]]
        with ThreadPoolExecutor(max_workers=4) as pool:
            data.scorecards = dict(zip(names, pool.map(lambda n: latest_scorecard(owner, n, branches.get(n, "main"), api, cache), names)))
    if config.get("scorecard_badge"):
        data.own_scorecard = latest_scorecard(owner, owner, branches.get(owner, "main"), api, cache)
    found = {"items": []} if api.lite else api.try_get(f"/search/issues?q=author:{owner}+type:pr+is:merged+-user:{owner}&per_page=10", {"items": []})
    data.contribs = [{"repo": i["repository_url"].rsplit("/repos/", 1)[-1], "title": i["title"], "url": i["html_url"], "date": (i.get("closed_at") or "")[:10]} for i in found.get("items", [])]
    data.search_ok = "search" not in api.resource_limited
    return data


# ── history: one point per UTC day, feeds the trend tile ────────────────────
HISTORY_FILE = "data/history.json"
HISTORY_CAP = 365
BACKFILL_DAYS = 30


def supply_coverage(entry: dict) -> float | None:
    """Average share (percent) of repos with Dependabot, CodeQL and fully pinned actions; None when posture was not recorded."""
    try:
        shares = [100 * entry["dependabot"] / entry["repos"], 100 * entry["codeql"] / entry["repos"], 100 * entry["pinned"] / entry["with_flows"]]
    except (KeyError, TypeError, ZeroDivisionError):
        return None
    return round(sum(shares) / 3, 1)


def history_entry(today: date, security: dict[str, dict], repos: list[dict], ci_runs: dict[str, list[dict]], dependabot_open: int, uptime: dict[str, dict] | None = None) -> dict:
    s = posture(security, repos)
    m = ci_health(ci_runs, dependabot_open)
    entry = {"date": today.isoformat(), "repos": s["repos"], "dependabot": s["dependabot"], "codeql": s["codeql"], "pinned": s["pinned"], "with_flows": s["with_flows"],
            "license": s["license"], "ci_green": m["green"], "ci_median_secs": round(m["median_secs"]) if m["median_secs"] else None, "dependabot_open": dependabot_open}
    sample = uptime_sample(uptime or {})
    if sample:
        entry["uptime"] = sample
    return entry


def backfill_ci(ci_runs: dict[str, list[dict]], today: date, first_real: str | None = None) -> list[dict]:
    """Daily CI green percent for the last BACKFILL_DAYS days before today, from runs that carry a UTC day.

    Only CI health can be reconstructed: posture counts (Dependabot, CodeQL, pins) are not in the run data, so these points hold none."""
    cut = (today - timedelta(days=BACKFILL_DAYS)).isoformat()
    stop = min(today.isoformat(), first_real or today.isoformat())
    per_day: dict[str, list[bool]] = {}
    for runs in ci_runs.values():
        for r in runs:
            if r.get("day") and cut <= r["day"] < stop:
                per_day.setdefault(r["day"], []).append(r["ok"])
    return [{"date": d, "ci_green": round(100 * sum(v) / len(v)), "backfilled": True} for d, v in sorted(per_day.items())]


def update_history(history: list[dict], entry: dict | None, backfill: list[dict] | None = None) -> list[dict]:
    """Append `entry` unless its day is already recorded (once per UTC day), add backfilled days that are missing, cap, order by date."""
    by_day = {e["date"]: e for e in history}
    for e in backfill or []:
        by_day.setdefault(e["date"], e)
    if entry:
        current = by_day.setdefault(entry["date"], entry)
        if entry.get("uptime") and not current.get("uptime"):  # the day's first entry stays, but may still gain its uptime sample
            by_day[entry["date"]] = {**current, "uptime": entry["uptime"]}
    return [by_day[d] for d in sorted(by_day)][-HISTORY_CAP:]


def load_history(path: Path) -> list[dict]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [e for e in data if isinstance(e, dict) and isinstance(e.get("date"), str)] if isinstance(data, list) else []


def dump_history(history: list[dict]) -> str:
    return json.dumps(history, indent=1, sort_keys=True, ensure_ascii=False) + "\n"


def trend_series(history: list[dict], lab: dict) -> list[dict]:
    supply = [(e["date"], supply_coverage(e), False) for e in history if supply_coverage(e) is not None]
    ci = [(e["date"], e["ci_green"], bool(e.get("backfilled"))) for e in history if e.get("ci_green") is not None]
    return [{"name": lab["trend_supply"], "colour": "#b8bb26", "points": supply}, {"name": lab["trend_ci"], "colour": "#fabd2f", "points": ci}]


def trend_tile(history: list[dict], lab: dict) -> str:
    import build_art

    series = trend_series(history, lab)
    latest = "; ".join(f"{s['name']} {s['points'][-1][1]:g}%" for s in series if s["points"])
    desc = f"{lab['trend_desc']} {latest}." if latest else lab["trend_desc"]
    return build_art.trend_svg(lab["trend_title"], desc, series, lab["trend_empty"], lab["trend_note"])


# ── uptime: probe the public apps, one sample per day goes into the history ──
PROBE_TIMEOUT = 10
PROBE_AGENT = "profile-uptime-probe"


def probe_site(url: str, opener=urllib.request.urlopen, clock=time.monotonic) -> dict:
    """One probe: {"ok": True|False|None, "ms": int|None}. 2xx and 3xx are up, 4xx and 5xx are down, a network error or timeout is unknown (None).

    HEAD first; a server that refuses HEAD (403, 405, 501) is asked again with GET. Never raises."""
    def attempt(method: str):
        started = clock()
        req = urllib.request.Request(url, method=method, headers={"User-Agent": PROBE_AGENT})
        try:
            with opener(req, timeout=PROBE_TIMEOUT) as resp:
                code = resp.status
        except urllib.error.HTTPError as e:
            code = e.code
        return code, max(1, round((clock() - started) * 1000))

    try:
        code, ms = attempt("HEAD")
        if code in (403, 405, 501):
            code, ms = attempt("GET")
    except Exception:  # URLError, timeout, TLS, reset, bad URL: the site is unknown, the build goes on
        return {"ok": None, "ms": None}
    return {"ok": code < 400, "ms": ms}


def probe_sites(sites: list[dict], probe=probe_site) -> dict[str, dict]:
    """Probe every configured site (in parallel, so the whole step stays within about one timeout). Never raises."""
    from concurrent.futures import ThreadPoolExecutor

    unknown = {"ok": None, "ms": None}
    if not sites:
        return {}
    try:
        with ThreadPoolExecutor(max_workers=min(8, len(sites))) as pool:
            results = list(pool.map(lambda s: probe(s["url"]), sites))
    except Exception:
        results = [unknown] * len(sites)
    return {s["name"]: r for s, r in zip(sites, results)}


def uptime_sample(probes: dict[str, dict]) -> dict[str, int]:
    """What the history keeps per site: latency in ms when up, 0 when down; unknown sites are left out."""
    return {name: (r["ms"] if r["ok"] else 0) for name, r in probes.items() if r.get("ok") is not None}


MIN_AVAIL_SAMPLES = 7  # fewer daily samples than this say nothing about 30-day availability


def uptime_samples(history: list[dict], name: str, today: date, days: int = 30) -> list[int]:
    """The daily samples (latency ms, 0 = down) of the last `days` days for one site."""
    cut = (today - timedelta(days=days)).isoformat()
    return [e["uptime"][name] for e in history if e["date"] > cut and isinstance(e.get("uptime"), dict) and name in e["uptime"]]


def availability(history: list[dict], name: str, today: date, days: int = 30, min_samples: int = MIN_AVAIL_SAMPLES) -> int | None:
    """Percent of the daily samples of the last `days` days in which the site was up; None while there are fewer than `min_samples`."""
    samples = uptime_samples(history, name, today, days)
    return round(100 * sum(1 for v in samples if v) / len(samples)) if len(samples) >= min_samples else None


def latency_band(ms: int | None) -> str:
    """Coarse response time, so the tile (and the generated commit) does not change on every jitter."""
    if ms is None:
        return "-"
    return "<0.5 s" if ms < 500 else "<1 s" if ms < 1000 else "<3 s" if ms < 3000 else ">3 s"


def latency_phrase(ms: int | None, lab: dict) -> str:
    band = latency_band(ms)
    if band == "-":
        return ""
    return lab["up_over"].format(t=band[1:]) if band.startswith(">") else lab["up_under"].format(t=band[1:])


def probe_status(name: str, probes: dict[str, dict], history: list[dict], lab: dict, today: date) -> tuple[str, str, str, str]:
    """(dot colour, status text, coverage text, plain state) of one probed site. A failed probe is "no data", never a failed build."""
    r = probes.get(name) or {"ok": None, "ms": None}
    status, colour, state = (lab["up_up"], "#b8bb26", "ok") if r["ok"] else (lab["up_down"], "#fb4934", "no") if r["ok"] is False else (lab["up_unknown"], "#a89984", "?")
    pct = availability(history, name, today)
    n = len(uptime_samples(history, name, today))
    coverage = lab["up_avail"].format(pct=pct) if pct is not None else (lab["up_day"] if n == 1 else lab["up_days"]).format(n=n) if n else ""
    return colour, ", ".join([status] + ([latency_phrase(r["ms"], lab)] if r["ok"] else [])), coverage, state


# ── homelab: what I host, from the config; only the probe of public URLs touches the network ──
def homelab_services(config: dict) -> list[dict]:
    return [s for s in (config.get("homelab") or {}).get("services", []) if s.get("name")]


def probe_targets(config: dict) -> list[dict]:
    """Every service that has a probe_url, as {"name", "url"}; the name is also the key in the history."""
    return [{"name": s["name"], "url": s["probe_url"]} for s in homelab_services(config) if s.get("probe_url")]


def homelab_counts(config: dict) -> tuple[int, int]:
    """(all services, public ones)"""
    services = homelab_services(config)
    return len(services), sum(1 for s in services if s.get("kind") == "public")


def homelab_host(config: dict, service: dict, lang: str) -> str:
    """The machine a service runs on: its own `host` (e.g. a gaming PC) or the home server named in `homelab.host`."""
    return pick_text(service, "host", lang) if service.get("host") else (config.get("homelab") or {}).get("host", "")


def homelab_summary(config: dict, lang: str) -> str:
    n, m = homelab_counts(config)
    lab = LABELS[lang]
    machines = {homelab_host(config, s, "en") for s in homelab_services(config)}
    where = (lab["hl_where_many"].format(k=len(machines)) if len(machines) > 1
             else lab["hl_where_host"].format(host=next(iter(machines))) if machines and next(iter(machines)) else lab["hl_where_one"])
    return lab["hl_summary"].format(n=n, m=m, where=where)


def homelab_tile(config: dict, lang: str, probes: dict[str, dict] | None = None, history: list[dict] | None = None, today: date | None = None) -> str | None:
    import build_art

    services, lab = homelab_services(config), LABELS[lang]
    if not services:
        return None
    probes, history, today = probes or {}, history or [], today or datetime.now(timezone.utc).date()
    cards, known = [], []
    for s in services:
        if s.get("kind") != "public":
            continue
        card = {"name": s["name"], "text": pick_text(s, "text", lang), "stack": s.get("stack", ""), "tag": " · ".join(x for x in (homelab_host(config, s, lang), lab["hl_public"]) if x), "colour": "#a89984"}  # grey until a probe says otherwise
        if s.get("probe_url"):
            colour, status, coverage, state = probe_status(s["name"], probes, history, lab, today)
            card.update(colour=colour, status=status, coverage=coverage)
            known.append(f"{s['name']} {state}")
        cards.append(card)
    # private services: the name only, never a description; one that runs on another machine than the home server says which
    private = [s["name"] + (f" ({pick_text(s, 'host', lang)})" if s.get("host") else "") for s in services if s.get("kind") != "public"]
    summary = homelab_summary(config, lang)
    desc = f"{lab['hl_desc']} {summary}." + (f" {', '.join(known)}." if known else "")
    return build_art.homelab_svg(lab["hl_title"], desc, summary, cards, lab["hl_private"], private, lab["hl_note"])


def render_homelab(config: dict, lang: str, data: Data) -> str:
    """Markdown under the tile: links to the public repos that belong to the services (the summary is in the tile)."""
    owner, lab = config["owner"], LABELS[lang]
    links = [f"<a href=\"https://github.com/{owner}/{s['repo']}\">{s['repo']}</a>" for s in homelab_services(config) if s.get("repo")]
    return f"<p align=\"center\">{lab['hl_links']}: " + ", ".join(links) + "</p>" if links else ""


# ── pure rendering (unit-tested) ────────────────────────────────────────────
def excluded(config: dict) -> set[str]:
    return {x.lower() for x in config.get("exclude", [])} | {config["profile_repo"].lower()}


def is_listed(repo: dict, exclude: set[str]) -> bool:
    return not repo.get("fork") and not repo.get("archived") and not repo.get("private") and repo["name"].lower() not in exclude


def listed_repos(config: dict, data: Data) -> list[dict]:
    exclude = excluded(config)
    return [r for r in data.repos if is_listed(r, exclude)]


def ci_badge(owner: str, repo: str, workflow: str | None) -> str:
    if not workflow:
        return "-"
    url = f"https://github.com/{owner}/{repo}/actions/workflows/{workflow}"
    return f"[![CI]({url}/badge.svg?branch=main)]({url})"


def latest_cell(item: dict, release: dict | None, pushed: str | None = None, lang: str = "en") -> str:
    if not release:  # no release: show when the repo last moved, so the table tells which projects are alive
        return f"{LABELS[lang]['updated']} {pushed[:10]}" if pushed else "-"
    cell = f"[{release['tag']}]({release['url']})"
    asset = pick_asset(release["assets"], item.get("asset"))
    if asset:
        kind = asset["name"].rsplit(".", 1)[-1].upper()
        cell += f" · [{kind}]({asset['url']})"
    return cell


def pick_text(item: dict, key: str, lang: str) -> str:
    return item.get(f"{key}_{lang}") or item[key]


def render_featured(config: dict, lang: str, data: Data) -> str:
    owner, lab = config["owner"], LABELS[lang]
    existing = {r["name"].lower() for r in listed_repos(config, data)}
    pushed = {r["name"].lower(): r.get("pushed_at") for r in data.repos}
    score_col = config.get("scorecard_column", True)
    rows = [f"| {lab['project']} | {lab['what']} | {lab['stack']} | {lab['latest']} | {lab['ci']} |" + (f" {lab['scorecard']} |" if score_col else ""),
            "| :-- | :-- | :-- | :-- | :-- |" + (" :-: |" if score_col else "")]
    for item in config["featured"]:
        repo = item["repo"]
        if repo.lower() not in existing:
            print(f"::warning::featured repo {repo} no longer exists or is not listed; skipped", file=sys.stderr)
            continue
        link = f"[**{item['name']}**](https://github.com/{owner}/{repo})"
        ci = item["ci"] if "ci" in item else data.workflows.get(repo)
        rows.append(f"| {link} | {pick_text(item, 'text', lang)} | {item['stack']} | {latest_cell(item, data.releases.get(repo), pushed.get(repo.lower()), lang)} | {ci_badge(owner, repo, ci or None)} |"
                    + (f" {scorecard_cell(owner, repo, data.scorecards.get(repo), lang)} |" if score_col else ""))
    return "\n".join(rows)


def _item(owner: str, item: str | dict, lang: str = "en") -> tuple[str, str]:
    repo = item if isinstance(item, str) else item["repo"]
    label = repo if isinstance(item, str) else item.get("label", repo)
    note = f" ({pick_text(item, 'note', lang)})" if isinstance(item, dict) and item.get("note") else ""
    return repo, f"[{label}](https://github.com/{owner}/{repo}){note}"


def render_groups(config: dict, lang: str, data: Data) -> str:
    owner = config["owner"]
    listed = listed_repos(config, data)
    existing = {r["name"].lower() for r in listed}
    placed = {i["repo"].lower() for i in config["featured"]}
    lines = []
    for group in config["groups"]:
        parts = []
        for raw in group["items"]:
            repo, text = _item(owner, raw, lang)
            placed.add(repo.lower())
            if repo.lower() in existing:
                parts.append(text)
            else:
                print(f"::warning::group '{group['title']}' lists {repo}, which no longer exists; skipped", file=sys.stderr)
        if parts:
            lines.append(f"- **{pick_text(group, 'title', lang)}** - " + " · ".join(parts))
    leftover = sorted((r["name"] for r in listed if r["name"].lower() not in placed), key=str.lower)
    if leftover:
        print("::notice::uncategorised repos: " + ", ".join(leftover), file=sys.stderr)
        title = config.get(f"uncategorised_title_{lang}") or config.get("uncategorised_title", "More")
        lines.append(f"- **{title}** - " + " · ".join(_item(owner, n)[1] for n in leftover))
    return "\n".join(lines)


def render_latest(config: dict, lang: str, data: Data) -> str:
    owner = config["owner"]
    found = [(rel["published"], name, rel) for name, rel in data.releases.items() if rel]
    found.sort(key=lambda t: (t[0], t[1]), reverse=True)
    lines = [f"- 📦 [**{name}** {rel['tag']}]({rel['url']}) - {published}" for published, name, rel in found[: config.get("latest_count", 5)]]
    return "\n".join(lines) if lines else "-"


def screenshot_strips(config: dict) -> list[tuple[int, list[dict]]]:
    """(strip number, shots): "screenshots" is strip 1 (img/screens.png), each "screenshot_groups" entry the next one."""
    lists = [config.get("screenshots", [])] + [g.get("shots", []) for g in config.get("screenshot_groups", [])]
    return list(enumerate(lists, 1))


def strip_files(number: int) -> tuple[str, str]:
    """Dark and light image of a strip; keep in step with strips() in build_screens.py."""
    suffix = "" if number == 1 else f"-{number}"
    return f"img/screens{suffix}.png", f"img/screens{suffix}-light.png"


def strip_links(owner: str, shots: list[dict]) -> str:
    """One link per app, in order of first appearance (two screenshots of the same app share a link)."""
    repos = list(dict.fromkeys(s["repo"] for s in shots))
    return " · ".join(f'<a href="https://github.com/{owner}/{r}">{escape(r)}</a>' for r in repos)


def render_shots(config: dict, data: Data, lang: str = "en") -> str:
    """The composed strips (scripts/build_screens.py), each with a caption linking every app."""
    owner = config["owner"]
    width = config.get("screenshot_width", 860)
    blocks = []
    for number, entries in screenshot_strips(config):
        shown = []
        for shot in entries:
            if (shot["repo"], shot["path"]) in data.images:
                shown.append(shot)
            else:
                print(f"::warning::screenshot {shot['repo']}/{shot['path']} not found; skipped", file=sys.stderr)
        if not shown:
            continue
        dark, light = strip_files(number)
        alt = escape(LABELS[lang]["shots"] + ": " + ", ".join(s["alt"] for s in shown), {chr(34): "&quot;"})
        links = strip_links(owner, shown)
        blocks.append(f'<div align="center">\n  <picture>\n    <source media="(prefers-color-scheme: dark)" srcset="{dark}" />\n'
                      f'    <img width="{width}" src="{light}" alt="{alt}" />\n  </picture>\n  <br />\n  <sub>{links}</sub>\n</div>')
    return "\n\n".join(blocks)


def _md_text(text: str, limit: int = 80) -> str:
    text = " ".join(text.split())
    text = text if len(text) <= limit else text[: limit - 1].rstrip() + "…"
    return text.replace("[", "\\[").replace("]", "\\]").replace("|", "\\|")


def render_now(config: dict, lang: str, data: Data) -> str:
    """The newest commit of each of the five most recently worked-on repos."""
    owner, latest = config["owner"], {}
    listed = {r["name"] for r in listed_repos(config, data)}
    for c in sorted(data.commits, key=lambda c: c["date"], reverse=True):
        if c["repo"] in listed and c["repo"] not in latest and not c["msg"].startswith("Merge "):
            latest[c["repo"]] = c
    rows = list(latest.values())[: config.get("now_count", 5)]
    return "\n".join(f"- 🔧 [**{c['repo']}**](https://github.com/{owner}/{c['repo']}/commit/{c['sha']}) - {_md_text(c['msg'])} ({c['date'][:10]})" for c in rows) or "-"


def render_contrib(config: dict, lang: str, data: Data) -> str:
    if not data.contribs:
        return ""
    lines = [f"### 🤝 {LABELS[lang]['contrib']}", ""]
    lines += [f"- [{_md_text(c['title'], 90)}]({c['url']}) - {c['repo']} ({c['date']})" for c in data.contribs]
    return "\n".join(lines)


def week_index(today: date) -> int:
    iso = today.isocalendar()
    return iso[0] * 53 + iso[1]


def pick_spotlight(config: dict, data: Data, today: date) -> dict | None:
    """The featured project of the week: rotates by ISO week, preferring projects that have a fresh image."""
    existing = {r["name"].lower() for r in listed_repos(config, data)}
    pool = [i for i in config["featured"] if i["repo"].lower() in existing]
    pool = [i for i in pool if i["repo"] in data.thumbs] or pool
    return pool[week_index(today) % len(pool)] if pool else None


def asset_kind(config: dict, item: dict, data: Data) -> str | None:
    rel = data.releases.get(item["repo"])
    asset = pick_asset(rel["assets"], item.get("asset")) if rel else None
    return asset["name"].rsplit(".", 1)[-1].upper() if asset else None


def render_spotlight(config: dict, lang: str, data: Data, today: date) -> str:
    """Wide card image (img/spotlight-<lang>.svg) with the links as text below it."""
    item = pick_spotlight(config, data, today)
    if not item:
        return ""
    owner, repo, rel = config["owner"], item["repo"], data.releases.get(item["repo"])
    links = [f'<a href="https://github.com/{owner}/{repo}">GitHub</a>']
    if rel:
        links.append(f'<a href="{rel["url"]}">{escape(rel["tag"])}</a>')
        asset = pick_asset(rel["assets"], item.get("asset"))
        if asset:
            links.append(f'<a href="{asset["url"]}">{escape(asset["name"].rsplit(".", 1)[-1].upper())}</a>')
    return (f'<div align="center">\n  <a href="https://github.com/{owner}/{repo}"><img src="img/spotlight-{lang}.svg" width="100%" alt="{escape(item["name"])}" /></a>\n'
            f'  <br />\n  <sub>{" · ".join(links)}</sub>\n</div>')


def render_cards(config: dict, lang: str, data: Data) -> str:
    """Card images (img/cards/<lang>/<repo>.svg), two per row, without a table so GitHub draws no borders."""
    owner = config["owner"]
    existing = {r["name"].lower() for r in listed_repos(config, data)}
    imgs = [f'  <a href="https://github.com/{owner}/{i["repo"]}"><img src="img/cards/{lang}/{i["repo"]}.svg" width="49%" alt="{escape(i["name"])}" /></a>'
            for i in config["featured"] if i["repo"].lower() in existing]
    return '<div align="center">\n' + "\n".join(imgs) + "\n</div>"


def language_shares(config: dict, data: Data, top: int = 6) -> list[tuple[str, float]]:
    totals: dict[str, int] = {}
    for repo in listed_repos(config, data):
        for name, size in data.languages.get(repo["name"], {}).items():
            totals[name] = totals.get(name, 0) + size
    grand = sum(totals.values())
    if not grand:
        return []
    ranked = sorted(totals.items(), key=lambda kv: (-kv[1], kv[0]))
    shares = [(n, s / grand * 100) for n, s in ranked[:top]]
    rest = sum(s for _, s in ranked[top:])
    if rest:
        shares.append(("", rest / grand * 100))  # "" is replaced by the localized "Other"
    return shares


def render_stats_svg(config: dict, lang: str, data: Data) -> str:
    lab = LABELS[lang]
    shares = language_shares(config, data)
    listed = listed_repos(config, data)
    counters = [
        (len(listed), lab["repos"]),
        (sum(1 for r in listed if data.workflows.get(r["name"])), lab["with_ci"]),
        (sum(1 for r in listed if data.releases.get(r["name"])), lab["with_releases"]),
        (sum(1 for r in listed if r.get("license")), lab["with_license"]),
    ]
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="700" height="200" viewBox="0 0 700 200" role="img" aria-labelledby="t">',
           f'<title id="t">{escape(lab["stats_title"])}</title>',
           '<style>text{font-family:"Segoe UI",Helvetica,Arial,sans-serif}</style>',
           '<rect x="1" y="1" width="698" height="198" rx="10" fill="#282828" stroke="#3c3836" stroke-width="2"/>',
           f'<text x="24" y="34" font-size="16" font-weight="600" fill="#fabd2f">{escape(lab["stats_title"])}</text>',
           '<clipPath id="bar"><rect x="24" y="48" width="652" height="14" rx="4"/></clipPath><g clip-path="url(#bar)">']
    x = 24.0
    for i, (_, pct) in enumerate(shares):
        width = 652 * pct / 100
        color = LANG_COLORS[i] if i < len(LANG_COLORS) and shares[i][0] else "#928374"
        out.append(f'<rect x="{x:.1f}" y="48" width="{width:.1f}" height="14" fill="{color}"/>')
        x += width
    out.append("</g>")
    for i, (name, pct) in enumerate(shares):
        col, row = i % 4, i // 4
        cx, cy = 24 + col * 165, 90 + row * 22
        color = LANG_COLORS[i] if i < len(LANG_COLORS) and name else "#928374"
        out.append(f'<rect x="{cx}" y="{cy - 9}" width="10" height="10" rx="2" fill="{color}"/>')
        out.append(f'<text x="{cx + 16}" y="{cy}" font-size="12" fill="#ebdbb2">{escape(name or lab["other"])} {pct:.1f}%</text>')
    out.append('<line x1="24" y1="140" x2="676" y2="140" stroke="#3c3836"/>')
    for i, (value, label) in enumerate(counters):
        cx = 24 + i * 165
        out.append(f'<text x="{cx}" y="170" font-size="24" font-weight="700" fill="#fe8019">{value}</text>')
        out.append(f'<text x="{cx}" y="188" font-size="11" fill="#a89984">{escape(label)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def fill_block(template: str, name: str, content: str) -> str:
    pattern = re.compile(rf"(<!-- {name}:START -->\n).*?(<!-- {name}:END -->)", re.S)
    if not pattern.search(template):
        raise ValueError(f"marker block {name} not found in template")
    return pattern.sub(lambda m: m.group(1) + content + "\n" + m.group(2), template, count=1)


def build(config: dict, lang: str, template: str, data: Data, today: date | None = None) -> str:
    out = template
    today = today or datetime.now(timezone.utc).date()
    blocks = {"LATEST": render_latest(config, lang, data), "NOW": render_now(config, lang, data), "SHOTS": render_shots(config, data, lang),
              "SPOTLIGHT": render_spotlight(config, lang, data, today), "CARDS": render_cards(config, lang, data), "CONTRIB": render_contrib(config, lang, data),
              "FEATURED": render_featured(config, lang, data), "MORE": render_groups(config, lang, data), "HOMELAB": render_homelab(config, lang, data)}
    for name, content in blocks.items():
        if f"<!-- {name}:START -->" in out:  # a template may omit a block
            out = fill_block(out, name, content)
    return out


# ── generated artwork ───────────────────────────────────────────────────────
def load_thumbs(config: dict, data: Data, today: date) -> tuple[dict[str, tuple[str, str]], tuple[str, str] | None]:
    """Download and shrink the fresh thumbnails: card sizes, plus a bigger one for the project of the week.
    Needs Pillow; without it cards get a placeholder banner."""
    import build_art

    owner, cards = config["owner"], {}
    spot_item, spot = pick_spotlight(config, data, today), None
    for item in config["featured"]:
        repo = item["repo"]
        if repo not in data.thumbs:
            continue
        branch = next((r.get("default_branch", "main") for r in data.repos if r["name"] == repo), "main")
        raw = build_art.fetch_bytes(f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{item['image']}")
        if not raw:
            continue
        thumb = build_art.thumbnail(raw)
        if thumb:
            cards[repo] = thumb
        if spot_item is item:
            spot = build_art.thumbnail(raw, build_art.SPOT_BOX["portrait"], build_art.SPOT_BOX["wide"])
    return cards, spot


def infra_spec(config: dict, lang: str) -> tuple | None:
    spec = config.get("infra")
    if not spec:
        return None
    pick = lambda items: [(pick_text(i, "title", lang), pick_text(i, "sub", lang)) for i in items]
    return (LABELS[lang]["infra"], pick_text(spec["pipeline_head"], "title", lang), pick(spec["pipeline"]), pick_text(spec["stack_head"], "title", lang), pick(spec["stack"]), spec.get("chips", []))


def art_files(config: dict, data: Data, root: Path, thumbs: dict, today: date, spot_thumb: tuple[str, str] | None = None, history: list[dict] | None = None, probes: dict[str, dict] | None = None) -> dict[str, str]:
    """Every generated SVG, keyed by repo-relative path."""
    import build_art

    files: dict[str, str] = {}
    listed = listed_repos(config, data)
    existing = {r["name"].lower() for r in listed}
    pushed = {r["name"]: r.get("pushed_at") for r in data.repos}
    for out in config["outputs"]:
        lang, lab = out["lang"], LABELS[out["lang"]]
        for item in (config["featured"] if config.get("cards", True) else []):
            if item["repo"].lower() in existing:
                files[f"img/cards/{lang}/{item['repo']}.svg"] = build_art.card_svg(item["name"], pick_text(item, "text", lang), item["stack"], data.releases.get(item["repo"]), pushed.get(item["repo"]), thumbs.get(item["repo"]), lab["updated"], lab["no_release"], asset_kind(config, item, data))
        spot = pick_spotlight(config, data, today) if config.get("spotlight", True) else None
        if spot:
            files[f"img/spotlight-{lang}.svg"] = build_art.spotlight_svg(spot["name"], pick_text(spot, "text", lang), spot["stack"], data.releases.get(spot["repo"]), pushed.get(spot["repo"]), spot_thumb, lab["updated"], lab["no_release"], asset_kind(config, spot, data))
        if out.get("ci_health"):
            m = ci_health(data.ci_runs, data.dependabot_open)
            red = len(m["red_now"])
            tiles = [(f"{m['green']}%" if m["green"] is not None else "-", lab["ci_green"], "#b8bb26"), (format_duration(m["median_secs"]), lab["ci_median"], "#fabd2f"),
                     (str(m["runs"]), lab["ci_runs"], "#ebdbb2"), (str(red), lab["ci_red"], "#b8bb26" if red == 0 else "#fb4934"), (str(m["dependabot"]), lab["ci_dependabot"], "#fe8019")]
            files[out["ci_health"]] = build_art.ci_health_svg(lab["ci_title"], tiles)
        if out.get("dora"):
            d = delivery(data.release_dates, data.pr_hours, data.ci_runs, today, data.prerelease_dates)
            tiles = [(str(d["releases_per_month"]), lab["dora_releases"], "#b8bb26"), (str(d["prereleases_per_month"]), lab["dora_pre"], "#a89984"), (format_hours(d["pr_median_hours"]), lab["dora_pr"], "#fabd2f"),
                     (str(d["prs"]), lab["dora_prs"], "#ebdbb2"), (f"{d['fail_pct']}%" if d["fail_pct"] is not None else "-", lab["dora_fail"], "#fe8019")]
            files[out["dora"]] = build_art.ci_health_svg(lab["dora_title"], tiles)
        if out.get("security") and data.security:
            s = posture(data.security, data.repos)
            def tile(count, total, key):
                colour = "#b8bb26" if count == total else "#fabd2f" if count else "#a89984"
                return (f"{count}/{total}", lab[key], colour)
            tiles = [tile(s["dependabot"], s["repos"], "sec_dependabot"), tile(s["codeql"], s["repos"], "sec_codeql"),
                     tile(s["pinned"], s["with_flows"], "sec_pinned"), tile(s["license"], s["repos"], "sec_license")]
            known = list(data.protection.values())
            if known and None not in known:  # a partly unknown count would be a guess: leave the tile out until every repo answered
                tiles.append(tile(sum(known), len(known), "sec_protected"))
            files[out["security"]] = build_art.ci_health_svg(lab["sec_title"], tiles)
        if out.get("trend") and history is not None:
            files[out["trend"]] = trend_tile(history, lab)
        if out.get("homelab"):
            tile_svg = homelab_tile(config, lang, probes, history or [], today)
            if tile_svg:
                files[out["homelab"]] = tile_svg
        if out.get("infra"):
            spec = infra_spec(config, lang)
            if spec:
                files[out["infra"]] = build_art.infra_svg(*spec)
        if out.get("activity"):
            files[out["activity"]] = build_art.activity_svg(data.commit_dates if data.commit_dates is not None else [c["date"] for c in data.commits], data.release_dates, today, lab["activity"], lab["commits"], lab["releases"])
    roles = config.get("roles") or ["Kotlin dev", "Linux tinkerer", "Claude pair-programmer"]
    files["img/tagline.svg"] = build_art.tagline_svg(roles)
    if config.get("scorecard_badge") and data.own_scorecard is not None:  # no score at all: the last good image stays
        files[config["scorecard_badge"]] = build_art.scorecard_badge_svg(data.own_scorecard)
    released = sorted(((rel["published"], name, rel["tag"]) for name, rel in data.releases.items() if rel), reverse=True)
    last = max((c["date"] for c in data.commits), default=None) or max((p for p in pushed.values() if p), default=None)
    facts = dict(repos=len(listed), released=len(released), latest=f"{released[0][1]} {released[0][2]}" if released else "-", last_push=build_art.relative_days(last, today) if last else "-")
    for kind, name in (("wide", "terminal"), ("compact", "terminal-compact")):
        tpl = root / "img" / f"{name}.tpl.svg"
        if tpl.exists():
            files[f"img/{name}.svg"] = build_art.fill_terminal(tpl.read_text(encoding="utf-8"), kind, **facts)
    return files


# ── CLI ─────────────────────────────────────────────────────────────────────
def read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8") if path.exists() else ""


START_MIN, START_MIN_LITE = 250, 120  # fewer API calls left than this: do not even start (a warm full run needs ~120, a lite one ~30)
SEARCH_BLOCKS = {"CONTRIB"}  # README blocks that come from the search API
SEARCH_TILES = ("ci_health", "dora")  # outputs keys of the SVGs that use search data
STALE_DAYS_FAIL = 2  # a degraded run turns into a failure (so the watchdog alerts) once the last good refresh is this old


def keep_generated_sections(template: str, existing: str, only: set[str] | None = None) -> str:
    """The template with every generated block (or just those in `only`) taken over unchanged from the existing README."""
    out = template
    for name in re.findall(r"<!-- ([A-Z_]+):START -->", template):
        if only is not None and name not in only:
            continue
        pattern = re.compile(rf"<!-- {name}:START -->\n.*?<!-- {name}:END -->", re.S)
        old = pattern.search(existing)
        if old:
            out = pattern.sub(lambda m: old.group(0), out, count=1)
    return out


def keep_previous(root: Path, config: dict, reason: str, today: date, check: bool) -> int:
    """The API is unusable (rate limit, mostly failing): leave all generated data as it is instead of committing a degraded README.

    Only the hand-written text of the templates is applied. Exit 0, so one starved run is not a failure; but when the last
    good refresh (history.json) is STALE_DAYS old the run fails, which lets readme-watchdog.yml open its issue."""
    print(f"::warning::README refresh skipped, generated sections kept as they are: {reason}")
    stale = False
    for out in config["outputs"]:
        template = read_text(root / out["template"])
        newline = "\r\n" if "\r\n" in template else "\n"
        target = root / out["target"]
        existing = read_text(target).replace("\r\n", "\n")
        if not existing:
            continue
        text = keep_generated_sections(template.replace("\r\n", "\n"), existing).replace("\n", newline)
        if text != read_text(target):
            stale = True
            if not check:
                target.write_bytes(text.encode("utf-8"))
            print(f"{out['target']} {'is out of date' if check else 'updated'} (template text only)")
    real = [e["date"] for e in load_history(root / HISTORY_FILE) if not e.get("backfilled")]
    age = (today - date.fromisoformat(max(real))).days if real else 0
    if age >= STALE_DAYS_FAIL:
        print(f"::error::the last good refresh is {age} days old and the API is still unusable: {reason}")
        return 1
    return 1 if (stale and check) else 0


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--check", action="store_true", help="exit 1 if a generated file is out of date, do not write")
    args = parser.parse_args()
    root = Path(args.root)
    config = json.loads((root / "profile.config.json").read_text(encoding="utf-8"))
    today = datetime.now(timezone.utc).date()
    lite = os.environ.get("GITHUB_EVENT_NAME") == "pull_request"  # a pull request only validates: it must stay cheap
    api = Api(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"), lite=lite)
    cache = KeyedCache(root / CACHE_FILE)
    left = api.rate_limit_remaining()
    try:
        if left is not None and left < (START_MIN_LITE if lite else START_MIN):
            raise RateLimited(f"only {left} API requests left in this window (the budget is shared by every run of the repo)")
        data = collect(config, api, today, cache)
        if api.too_many_failures():
            raise RateLimited(f"{api.failures} of {api.requests} API requests failed")
    except (RateLimited, urllib.error.URLError, TimeoutError) as exc:
        print(api.summary())
        return keep_previous(root, config, str(exc), today, args.check)
    thumbs, spot_thumb = load_thumbs(config, data, today)

    stale = False
    files: dict[str, str] = {}
    for out in config["outputs"]:
        lang = out["lang"]
        template = read_text(root / out["template"])
        newline = "\r\n" if "\r\n" in template else "\n"
        text = build(config, lang, template.replace("\r\n", "\n"), data, today)
        if not data.search_ok:  # contributions come from the search API: keep that block as it was
            text = keep_generated_sections(text, read_text(root / out["target"]).replace("\r\n", "\n"), SEARCH_BLOCKS)
        files[out["target"]] = text.replace("\n", newline)
        files[out["stats"]] = render_stats_svg(config, lang, data)
    history_path = root / HISTORY_FILE
    history = load_history(history_path)
    probes = probe_sites(probe_targets(config))
    entry = history_entry(today, data.security, data.repos, data.ci_runs, data.dependabot_open, probes) if data.security and data.search_ok else None
    first_real = next((e["date"] for e in history if not e.get("backfilled")), None)
    history_new = update_history(history, entry, backfill_ci(data.ci_runs, today, first_real))
    # a pull request only validates: history is committed by the scheduled run on main, never by a PR or --check
    if history_new != history and not args.check and os.environ.get("GITHUB_EVENT_NAME") != "pull_request":
        history_path.parent.mkdir(parents=True, exist_ok=True)
        history_path.write_bytes(dump_history(history_new).encode("utf-8"))
        print(f"{HISTORY_FILE} updated")
    files.update(art_files(config, data, root, thumbs, today, spot_thumb, history_new, probes))
    if not data.search_ok:  # the tiles that need search data (open Dependabot PRs, PR lead time) keep their last good image
        print(f"::warning::search API rate limit reached ({api.resource_limited.get('search')}): CONTRIB, CI health, delivery tiles and today's history point are left as they were")
        for out in config["outputs"]:
            for key in SEARCH_TILES:
                files.pop(out.get(key, ""), None)
    if not lite and not args.check and cache.save():
        print(f"{CACHE_FILE} updated")
    for rel, content in files.items():
        target = root / rel
        if content == read_text(target):
            continue
        stale = True
        if not args.check:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(content.encode("utf-8"))
        print(f"{rel} {'is out of date' if args.check else 'updated'}")
    if not stale:
        print("everything is up to date")
    print(api.summary())
    return 1 if (stale and args.check) else 0


if __name__ == "__main__":
    sys.exit(main())
