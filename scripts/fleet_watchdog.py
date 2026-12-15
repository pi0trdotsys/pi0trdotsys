#!/usr/bin/env python3
"""Fleet watchdog: one issue that lists every public repo whose default branch is red.

A (repo, workflow) pair is red when the two newest completed push runs on the default branch
both failed (like readme-watchdog, this ignores flaky one-offs). Standard library only.

Usage: fleet_watchdog.py [--owner NAME] [--issue-repo OWNER/REPO] [--dry-run]
Environment: GITHUB_TOKEN (public data is enough for reading; issues: write for the issue).
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone

API = "https://api.github.com"
TITLE = "Fleet watchdog: main is red"
# Workflows that say nothing about the health of the code (matched case-insensitively on the name).
IGNORED = re.compile(r"fleet watchdog|readme watchdog|scorecard|dependabot|automerge|auto-merge", re.I)
# A red workflow whose newest failure is older than this is most likely a deleted or abandoned one.
STALE_DAYS = 60


def api(method, path, token, body=None):
    """One REST call, returns parsed JSON (or None for an empty body)."""
    url = path if path.startswith("http") else API + path
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(url, data=data, method=method)
    req.add_header("Accept", "application/vnd.github+json")
    req.add_header("X-GitHub-Api-Version", "2022-11-28")
    req.add_header("User-Agent", "fleet-watchdog")
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    if data is not None:
        req.add_header("Content-Type", "application/json")
    with urllib.request.urlopen(req, timeout=30) as resp:
        raw = resp.read()
    return json.loads(raw) if raw else None


def list_repos(owner, token, get=api):
    """Public, non-archived, non-fork repos of the owner (paginated, 100 per page)."""
    repos, page = [], 1
    while True:
        batch = get("GET", f"/users/{owner}/repos?type=owner&per_page=100&page={page}", token)
        repos += batch
        if len(batch) < 100:
            break
        page += 1
    return [r for r in repos if not r.get("archived") and not r.get("fork") and not r.get("private")]


def find_red(runs, now):
    """Red workflows from one repo's completed push runs, newest first.

    Returns a list of dicts: workflow, url (newest failed run), since (start of the failing streak).
    """
    by_workflow = {}
    for run in runs:
        if run.get("event") != "push" or run.get("conclusion") not in ("success", "failure"):
            continue
        name = run.get("name") or ""
        if IGNORED.search(name):
            continue
        by_workflow.setdefault(run["workflow_id"], []).append(run)
    red = []
    for items in by_workflow.values():
        items.sort(key=lambda r: r["created_at"], reverse=True)
        if len(items) < 2 or items[0]["conclusion"] != "failure" or items[1]["conclusion"] != "failure":
            continue
        streak = []
        for run in items:
            if run["conclusion"] != "failure":
                break
            streak.append(run)
        newest = parse_time(streak[0]["created_at"])
        if now - newest > timedelta(days=STALE_DAYS):
            continue
        red.append({"workflow": items[0]["name"], "url": streak[0]["html_url"], "since": streak[-1]["created_at"]})
    return sorted(red, key=lambda r: r["workflow"])


def parse_time(value):
    return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)


def scan(owner, token, now, get=api):
    """Returns (rows, errors): rows is a sorted list of (repo, workflow, url, since)."""
    rows, errors = [], []
    for repo in list_repos(owner, token, get):
        name, branch = repo["name"], repo["default_branch"]
        try:
            data = get("GET", f"/repos/{owner}/{name}/actions/runs?branch={branch}&event=push&status=completed&per_page=50", token)
        except urllib.error.HTTPError as err:
            errors.append(f"{name}: HTTP {err.code}")
            continue
        for red in find_red(data.get("workflow_runs", []), now):
            rows.append((name, red["workflow"], red["url"], red["since"]))
    return sorted(rows), errors


def render(rows, owner):
    lines = [
        f"These public repos of `{owner}` have a red default branch: the latest two completed push runs of the workflow both failed.",
        "",
        "| Repo | Workflow | Latest failed run | Failing since (UTC) |",
        "| --- | --- | --- | --- |",
    ]
    for repo, workflow, url, since in rows:
        lines.append(f"| [{repo}](https://github.com/{owner}/{repo}) | {workflow} | [run]({url}) | {since.replace('T', ' ').rstrip('Z')} |")
    lines += ["", "Kept up to date by the Fleet watchdog workflow; this issue closes itself when everything is green again."]
    return "\n".join(lines)


def sync_issue(rows, owner, issue_repo, token, get=api, title=TITLE, body=None):
    """Open, update in place or close the single alert issue called `title`. Returns a short action string.

    `body` is the issue text when rows is not empty (default: render(rows, owner))."""
    issues = get("GET", f"/repos/{issue_repo}/issues?state=open&per_page=100", token)
    issue = next((i for i in issues if i["title"] == title and "pull_request" not in i), None)
    if not rows:
        if not issue:
            return "green, no issue open"
        get("POST", f"/repos/{issue_repo}/issues/{issue['number']}/comments", token, {"body": "All clear again."})
        get("PATCH", f"/repos/{issue_repo}/issues/{issue['number']}", token, {"state": "closed", "state_reason": "completed"})
        return f"closed #{issue['number']}"
    body = body if body is not None else render(rows, owner)
    if not issue:
        created = get("POST", f"/repos/{issue_repo}/issues", token, {"title": title, "body": body})
        return f"opened #{created['number']}"
    if issue.get("body") == body:
        return f"#{issue['number']} already up to date"
    get("PATCH", f"/repos/{issue_repo}/issues/{issue['number']}", token, {"body": body})
    return f"updated #{issue['number']}"


def main(argv=None, get=api):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--owner", default=os.environ.get("GITHUB_REPOSITORY_OWNER", "pi0trdotsys"))
    parser.add_argument("--issue-repo", default=os.environ.get("GITHUB_REPOSITORY", "pi0trdotsys/pi0trdotsys"))
    parser.add_argument("--dry-run", action="store_true", help="print the issue body, change nothing")
    args = parser.parse_args(argv)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    rows, errors = scan(args.owner, token, datetime.now(timezone.utc), get)
    for err in errors:
        print(f"warning: could not read runs for {err}", file=sys.stderr)
    if args.dry_run:
        print(render(rows, args.owner) if rows else "All green: no issue would be opened.")
        return 0
    if errors and not rows:
        # Unreadable repos could hide a red one: never close the issue on partial data.
        print("Some repos were unreadable and nothing is red; leaving the issue as it is.")
        return 0
    print(sync_issue(rows, args.owner, args.issue_repo, token, get))
    return 0


if __name__ == "__main__":
    sys.exit(main())
