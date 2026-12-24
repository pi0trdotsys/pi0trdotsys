#!/usr/bin/env python3
"""Branch protection drift: one issue that lists every public repo whose default branch lost its required checks.

Everything is read from the public REST API: GET /repos/{o}/{r}/branches/{b} carries `protected` and
`protection.required_status_checks` for anyone, so no admin token (and no new secret) is involved.

Detects, for each public repo that is not listed in profile.config.json "protection_exceptions":
  1. no branch protection, or protection without required status checks;
  2. a required check name that no check run of the newest default-branch commits or pull requests reports any more (rename drift:
     the pull request would wait forever for a check that never comes);
  3. a required check name that still contains a literal `${{` (a matrix job): GitHub reports that raw name only while the job is
     skipped, so once the job really runs the pull request waits for a name that never comes;
  4. `lint / actionlint` or `lint / zizmor` not reporting on the default branch.

Standard library only; about two requests per repo, plus a few for repos with a suspect result.
Usage: protection_drift.py [--owner NAME] [--issue-repo OWNER/REPO] [--config FILE] [--dry-run]
Environment: GITHUB_TOKEN (public data is enough for reading; issues: write for the issue).
"""

import argparse
import json
import os
import sys
import urllib.error
from pathlib import Path

import fleet_watchdog as fw

TITLE = "Branch protection drift"
LINT_CHECKS = ("lint / actionlint", "lint / zizmor")
MIN_REMAINING = 250  # core requests that must be left before the scan starts; a full scan needs about 160
UNEXPANDED = "${{"   # an expression that GitHub never filled in, e.g. "Tests (${{ matrix.variant }})"
HISTORY = 3          # newest commits whose check runs count as "still reported" (a docs-only commit may skip a path-filtered workflow)


def lint_reports(ctx: str, seen: set[str]) -> bool:
    """True when `ctx` ("lint / zizmor") is reported; a repo may name its own job "actionlint / zizmor", so the tool name decides."""
    return any(n == ctx or n.endswith(" / " + ctx.split(" / ")[1]) for n in seen)


def required_contexts(branch: dict) -> list[str]:
    """Names of the required status checks of a /branches/{b} answer (empty when unprotected)."""
    if not branch.get("protected"):
        return []
    rsc = (branch.get("protection") or {}).get("required_status_checks") or {}
    names = list(rsc.get("contexts") or []) + [c.get("context") for c in rsc.get("checks") or []]
    return sorted({n for n in names if n})


def enforces_checks(branch: dict) -> bool:
    return bool(required_contexts(branch))


def load_exceptions(config_path: Path) -> set[str]:
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return set()
    return {x.lower() for x in config.get("protection_exceptions", [])}


def reported_names(owner, repo, sha, token, get, statuses=False) -> set[str]:
    """Check-run names (and, on request, legacy commit-status contexts) reported on one commit."""
    runs = get("GET", f"/repos/{owner}/{repo}/commits/{sha}/check-runs?per_page=100", token)
    names = {c["name"] for c in runs.get("check_runs", [])}
    if statuses:
        names |= {s["context"] for s in get("GET", f"/repos/{owner}/{repo}/commits/{sha}/status?per_page=100", token).get("statuses", [])}
    return names


def check_repo(owner, repo, token, get=fw.api):
    """Problems of one repo as a list of (kind, detail). Raises HTTPError when the repo cannot be read."""
    name, default = repo["name"], repo["default_branch"]
    branch = get("GET", f"/repos/{owner}/{name}/branches/{default}", token)
    required = required_contexts(branch)
    problems = []
    if not branch.get("protected"):
        problems.append(("no protection", f"`{default}` is not protected"))
    elif not required:
        problems.append(("no required checks", f"`{default}` is protected but requires no status checks"))
    raw = [c for c in required if UNEXPANDED in c]  # wrong whether or not it reports right now
    problems += [("unexpanded name", f"required `{c}` contains a literal `{UNEXPANDED}`: only a skipped matrix job reports that name") for c in raw]
    required = [c for c in required if c not in raw]

    def suspect(seen):
        return any(c not in seen for c in required) or not all(lint_reports(c, seen) for c in LINT_CHECKS)

    sha = branch["commit"]["sha"]
    seen = reported_names(owner, name, sha, token, get)
    if suspect(seen):  # suspect: look at the previous commits and legacy statuses before crying wolf
        commits = get("GET", f"/repos/{owner}/{name}/commits?sha={default}&per_page={HISTORY}", token)
        shas = [c["sha"] for c in commits][:HISTORY]
        for older in shas:
            seen |= reported_names(owner, name, older, token, get, statuses=True)
    if suspect(seen):  # still suspect: checks that run on pull requests only never report on the default branch
        pulls = get("GET", f"/repos/{owner}/{name}/pulls?state=all&base={default}&sort=updated&direction=desc&per_page=2", token)
        for pull in pulls:
            seen |= reported_names(owner, name, pull["head"]["sha"], token, get, statuses=True)
    for ctx in required:
        if ctx not in seen:
            problems.append(("renamed or missing check", f"required `{ctx}` is not reported by the latest {HISTORY} commits or the newest pull requests"))
    for ctx in LINT_CHECKS:
        if not lint_reports(ctx, seen):
            problems.append(("lint not reporting", f"`{ctx}` does not report on `{default}`"))
    return problems


def scan(owner, token, exceptions, get=fw.api):
    """Returns (rows, errors, expected, enforcing): rows is a sorted list of (repo, kind, detail)."""
    rows, errors, expected, enforcing = [], [], 0, 0
    for repo in fw.list_repos(owner, token, get):
        if repo["name"].lower() in exceptions:
            continue
        expected += 1
        try:
            problems = check_repo(owner, repo, token, get)
        except urllib.error.HTTPError as err:
            errors.append(f"{repo['name']}: HTTP {err.code}")
            continue
        rows += [(repo["name"], kind, detail) for kind, detail in problems]
        enforcing += not any(kind in ("no protection", "no required checks") for kind, _ in problems)
    return sorted(rows), errors, expected, enforcing


def render(rows, owner, expected, enforcing):
    lines = [
        f"{enforcing} of {expected} public repos of `{owner}` enforce required status checks on the default branch "
        "(repos listed under `protection_exceptions` in `profile.config.json` are not checked).",
        "",
        "| Repo | Problem | Detail |",
        "| --- | --- | --- |",
    ]
    for repo, kind, detail in rows:
        lines.append(f"| [{repo}](https://github.com/{owner}/{repo}/settings/branches) | {kind} | {detail} |")
    lines += ["", "Kept up to date by the Protection drift workflow; this issue closes itself when the drift is gone."]
    return "\n".join(lines)


def enough_budget(token, get=fw.api) -> bool:
    """GET /rate_limit is free. Unknown answers do not block the scan; an almost empty core bucket does."""
    try:
        left = get("GET", "/rate_limit", token)["resources"]["core"]["remaining"]
    except (urllib.error.URLError, KeyError, TypeError):
        return True
    return left >= MIN_REMAINING


def main(argv=None, get=fw.api):
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--owner", default=os.environ.get("GITHUB_REPOSITORY_OWNER", "pi0trdotsys"))
    parser.add_argument("--issue-repo", default=os.environ.get("GITHUB_REPOSITORY", "pi0trdotsys/pi0trdotsys"))
    parser.add_argument("--config", default=str(root / "profile.config.json"))
    parser.add_argument("--dry-run", action="store_true", help="print the issue body, change nothing")
    args = parser.parse_args(argv)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")
    if not enough_budget(token, get):
        print("API budget is low; skipping this scan and leaving the issue as it is.")
        return 0
    rows, errors, expected, enforcing = scan(args.owner, token, load_exceptions(Path(args.config)), get)
    for err in errors:
        print(f"warning: could not read {err}", file=sys.stderr)
    print(f"{enforcing}/{expected} repos enforce required checks, {len(rows)} problems")
    if args.dry_run:
        print(render(rows, args.owner, expected, enforcing) if rows else "No drift: no issue would be opened.")
        return 0
    if errors and not rows:
        print("Some repos were unreadable and nothing drifted; leaving the issue as it is.")
        return 0
    print(fw.sync_issue(rows, args.owner, args.issue_repo, token, get, title=TITLE, body=render(rows, args.owner, expected, enforcing) if rows else None))
    return 0


if __name__ == "__main__":
    sys.exit(main())
