#!/usr/bin/env python3
"""Build README.md from README.tpl.md and profile.config.json.

Two blocks are generated:
  <!-- FEATURED:START --> ... <!-- FEATURED:END -->   table of featured projects with a CI badge
  <!-- MORE:START -->     ... <!-- MORE:END -->       grouped list of every other active repo

The featured texts and the groups live in profile.config.json. Any active, public, non-fork,
non-archived repo that is neither featured, grouped nor excluded is appended automatically to the
"uncategorised" group, so a new repo shows up on the profile without any manual edit.

Standard library only. Set GITHUB_TOKEN to avoid the anonymous API rate limit.
Usage: python scripts/build_readme.py [--check] [--root DIR]
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import urllib.request
from pathlib import Path

API = "https://api.github.com"


# ── GitHub API ──────────────────────────────────────────────────────────────
def api_get(path: str, token: str | None):
    req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "profile-readme-builder"})
    if token:
        req.add_header("Authorization", f"Bearer {token}")
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch_repos(owner: str, token: str | None) -> list[dict]:
    repos, page = [], 1
    while True:
        batch = api_get(f"/users/{owner}/repos?per_page=100&type=owner&page={page}", token)
        repos += batch
        if len(batch) < 100:
            return repos
        page += 1


NOT_CI = re.compile(r"dependabot|release|deploy|pages|crowdin|validate|nightly|daily", re.I)
LOOKS_LIKE_CI = re.compile(r"\b(ci|tests?|build|check)\b", re.I)


def pick_ci_workflow(workflows: list[dict]) -> str | None:
    """File name of the workflow that best represents CI, or None. Never falls back to an arbitrary workflow."""
    active = [w for w in workflows if w.get("state") == "active" and not w["path"].startswith("dynamic/")]
    for w in active:  # an explicit CI workflow wins
        if Path(w["path"]).name.lower() in ("ci.yml", "ci.yaml") or w["name"].strip().lower() == "ci":
            return Path(w["path"]).name
    for w in active:
        if not NOT_CI.search(w["name"]) and not NOT_CI.search(Path(w["path"]).stem) and (LOOKS_LIKE_CI.search(w["name"]) or LOOKS_LIKE_CI.search(Path(w["path"]).stem)):
            return Path(w["path"]).name
    return None


def fetch_ci_workflow(owner: str, repo: str, token: str | None) -> str | None:
    try:
        data = api_get(f"/repos/{owner}/{repo}/actions/workflows", token)
    except Exception as exc:  # network or permission trouble must not break the whole build
        print(f"::warning::cannot list workflows of {repo}: {exc}", file=sys.stderr)
        return None
    return pick_ci_workflow(data.get("workflows", []))

# ── pure rendering (unit-tested) ────────────────────────────────────────────
def is_listed(repo: dict, exclude: set[str]) -> bool:
    return not repo.get("fork") and not repo.get("archived") and not repo.get("private") and repo["name"].lower() not in exclude


def ci_badge(owner: str, repo: str, workflow: str | None) -> str:
    if not workflow:
        return "-"
    url = f"https://github.com/{owner}/{repo}/actions/workflows/{workflow}"
    return f"[![CI]({url}/badge.svg?branch=main)]({url})"


def render_featured(config: dict, existing: set[str], workflows: dict[str, str | None]) -> str:
    owner = config["owner"]
    rows = ["| Project | What it is | Stack | CI |", "| :-- | :-- | :-- | :-- |"]
    for item in config["featured"]:
        repo = item["repo"]
        if repo.lower() not in existing:
            print(f"::warning::featured repo {repo} no longer exists or is not listed; skipped", file=sys.stderr)
            continue
        link = f"[**{item['name']}**](https://github.com/{owner}/{repo})"
        rows.append(f"| {link} | {item['text']} | {item['stack']} | {ci_badge(owner, repo, workflows.get(repo))} |")
    return "\n".join(rows)


def _item(owner: str, item: str | dict) -> tuple[str, str]:
    repo = item if isinstance(item, str) else item["repo"]
    label = repo if isinstance(item, str) else item.get("label", repo)
    note = "" if isinstance(item, str) else (f" ({item['note']})" if item.get("note") else "")
    return repo, f"[{label}](https://github.com/{owner}/{repo}){note}"


def render_groups(config: dict, existing: set[str], listed: list[dict]) -> str:
    owner = config["owner"]
    placed = {i["repo"].lower() for i in config["featured"]}
    lines = []
    for group in config["groups"]:
        parts = []
        for raw in group["items"]:
            repo, text = _item(owner, raw)
            placed.add(repo.lower())
            if repo.lower() in existing:
                parts.append(text)
            else:
                print(f"::warning::group '{group['title']}' lists {repo}, which no longer exists; skipped", file=sys.stderr)
        if parts:
            lines.append(f"- **{group['title']}** - " + " · ".join(parts))
    leftover = sorted((r["name"] for r in listed if r["name"].lower() not in placed), key=str.lower)
    if leftover:
        print("::notice::uncategorised repos: " + ", ".join(leftover), file=sys.stderr)
        parts = [_item(owner, name)[1] for name in leftover]
        lines.append(f"- **{config.get('uncategorised_title', 'More')}** - " + " · ".join(parts))
    return "\n".join(lines)


def fill_block(template: str, name: str, content: str) -> str:
    pattern = re.compile(rf"(<!-- {name}:START -->\n).*?(<!-- {name}:END -->)", re.S)
    if not pattern.search(template):
        raise ValueError(f"marker block {name} not found in template")
    return pattern.sub(lambda m: m.group(1) + content + "\n" + m.group(2), template, count=1)


def build(config: dict, template: str, repos: list[dict], workflows: dict[str, str | None]) -> str:
    exclude = {x.lower() for x in config.get("exclude", [])} | {config["profile_repo"].lower()}
    listed = [r for r in repos if is_listed(r, exclude)]
    existing = {r["name"].lower() for r in listed}
    out = fill_block(template, "FEATURED", render_featured(config, existing, workflows))
    return fill_block(out, "MORE", render_groups(config, existing, listed))


# ── CLI ─────────────────────────────────────────────────────────────────────
def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--check", action="store_true", help="exit 1 if README.md is out of date, do not write")
    args = parser.parse_args()
    root = Path(args.root)
    token = os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")

    config = json.loads((root / "profile.config.json").read_text(encoding="utf-8"))
    template = (root / "README.tpl.md").read_bytes().decode("utf-8")
    newline = "\r\n" if "\r\n" in template else "\n"
    template = template.replace("\r\n", "\n")

    repos = fetch_repos(config["owner"], token)
    exclude = {x.lower() for x in config.get("exclude", [])} | {config["profile_repo"].lower()}
    existing = {r["name"] for r in repos if is_listed(r, exclude)}
    workflows = {}
    for i in config["featured"]:
        if i["repo"] not in existing:
            continue
        override = i.get("ci")
        workflows[i["repo"]] = (override or None) if "ci" in i else fetch_ci_workflow(config["owner"], i["repo"], token)

    result = build(config, template, repos, workflows).replace("\n", newline)
    target = root / "README.md"
    current = target.read_bytes().decode("utf-8") if target.exists() else ""
    if result == current:
        print("README.md is up to date")
        return 0
    if args.check:
        print("README.md is out of date")
        return 1
    target.write_bytes(result.encode("utf-8"))
    print("README.md updated")
    return 0


if __name__ == "__main__":
    sys.exit(main())
