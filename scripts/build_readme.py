#!/usr/bin/env python3
"""Build the profile README (English and Polish) from templates and profile.config.json.

Generated blocks inside a template (the markers stay in the output):
  <!-- LATEST:START -->   ... <!-- LATEST:END -->     the newest releases across the account
  <!-- SHOTS:START -->    ... <!-- SHOTS:END -->      a strip of app screenshots taken from the repos
  <!-- FEATURED:START --> ... <!-- FEATURED:END -->   featured table: latest release, download, CI badge
  <!-- MORE:START -->     ... <!-- MORE:END -->       every other active repo, grouped

It also writes the stats card (img/stats*.svg): languages by code size and a few account counters.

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
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from xml.sax.saxutils import escape

API = "https://api.github.com"

LABELS = {
    "en": {
        "project": "Project", "what": "What it is", "stack": "Stack", "latest": "Latest", "ci": "CI",
        "stats_title": "Languages by code size", "other": "Other", "shots": "Screenshots", "updated": "updated",
        "repos": "public repos", "with_ci": "with CI", "with_releases": "with releases", "with_license": "with a license",
    },
    "pl": {
        "project": "Projekt", "what": "Co to jest", "stack": "Stos", "latest": "Wersja", "ci": "CI",
        "stats_title": "Języki wg wielkości kodu", "other": "Inne", "shots": "Zrzuty ekranu", "updated": "akt.",
        "repos": "publicznych repo", "with_ci": "z CI", "with_releases": "z wydaniami", "with_license": "z licencją",
    },
}
LANG_COLORS = ["#fabd2f", "#b8bb26", "#fe8019", "#83a598", "#d3869b", "#8ec07c", "#d79921"]


# ── GitHub API ──────────────────────────────────────────────────────────────
class Api:
    def __init__(self, token: str | None):
        self.token = token
        self.cache: dict[str, object] = {}

    def get(self, path: str):
        if path in self.cache:
            return self.cache[path]
        req = urllib.request.Request(API + path, headers={"Accept": "application/vnd.github+json", "User-Agent": "profile-readme-builder"})
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        with urllib.request.urlopen(req, timeout=30) as resp:
            self.cache[path] = json.load(resp)
        return self.cache[path]

    def try_get(self, path: str, default=None):
        try:
            return self.get(path)
        except (urllib.error.URLError, TimeoutError, ValueError) as exc:  # one flaky call must not break the build
            print(f"::warning::{path}: {exc}", file=sys.stderr)
            return default


def fetch_repos(owner: str, api: Api) -> list[dict]:
    repos, page = [], 1
    while True:
        batch = api.get(f"/users/{owner}/repos?per_page=100&type=owner&page={page}")
        repos += batch
        if len(batch) < 100:
            return repos
        page += 1


# ── data model ──────────────────────────────────────────────────────────────
@dataclass
class Data:
    repos: list[dict]
    workflows: dict[str, str | None] = field(default_factory=dict)   # repo -> CI workflow file
    releases: dict[str, dict | None] = field(default_factory=dict)   # repo -> latest release summary
    languages: dict[str, dict[str, int]] = field(default_factory=dict)
    images: set[tuple[str, str]] = field(default_factory=set)        # (repo, path) that exist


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


def collect(config: dict, api: Api) -> Data:
    owner = config["owner"]
    repos = fetch_repos(owner, api)
    exclude = excluded(config)
    data = Data(repos=repos)
    for r in repos:
        if not is_listed(r, exclude):
            continue
        name = r["name"]
        wf = api.try_get(f"/repos/{owner}/{name}/actions/workflows", {"workflows": []})
        data.workflows[name] = pick_ci_workflow(wf.get("workflows", []))
        data.releases[name] = summarize_release(api.try_get(f"/repos/{owner}/{name}/releases?per_page=5", []))
        data.languages[name] = api.try_get(f"/repos/{owner}/{name}/languages", {})
    for shot in config.get("screenshots", []):
        if api.try_get(f"/repos/{owner}/{shot['repo']}/contents/{shot['path']}") is not None:
            data.images.add((shot["repo"], shot["path"]))
    return data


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
    rows = [f"| {lab['project']} | {lab['what']} | {lab['stack']} | {lab['latest']} | {lab['ci']} |", "| :-- | :-- | :-- | :-- | :-- |"]
    for item in config["featured"]:
        repo = item["repo"]
        if repo.lower() not in existing:
            print(f"::warning::featured repo {repo} no longer exists or is not listed; skipped", file=sys.stderr)
            continue
        link = f"[**{item['name']}**](https://github.com/{owner}/{repo})"
        ci = item["ci"] if "ci" in item else data.workflows.get(repo)
        rows.append(f"| {link} | {pick_text(item, 'text', lang)} | {item['stack']} | {latest_cell(item, data.releases.get(repo), pushed.get(repo.lower()), lang)} | {ci_badge(owner, repo, ci or None)} |")
    return "\n".join(rows)


def _item(owner: str, item: str | dict) -> tuple[str, str]:
    repo = item if isinstance(item, str) else item["repo"]
    label = repo if isinstance(item, str) else item.get("label", repo)
    note = "" if isinstance(item, str) else (f" ({item['note']})" if item.get("note") else "")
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
            repo, text = _item(owner, raw)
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


def render_shots(config: dict, data: Data, lang: str = "en") -> str:
    """One composed image (scripts/build_screens.py) plus a caption with a link to every app."""
    owner = config["owner"]
    shown = []
    for shot in config.get("screenshots", []):
        if (shot["repo"], shot["path"]) in data.images:
            shown.append(shot)
        else:
            print(f"::warning::screenshot {shot['repo']}/{shot['path']} not found; skipped", file=sys.stderr)
    if not shown:
        return ""
    alt = escape(LABELS[lang]["shots"] + ": " + ", ".join(s["alt"] for s in shown), {chr(34): "&quot;"})
    links = " · ".join(f'<a href="https://github.com/{owner}/{s["repo"]}">{escape(s["repo"])}</a>' for s in shown)
    width = config.get("screenshot_width", 860)
    return (f'<div align="center">\n  <picture>\n    <source media="(prefers-color-scheme: dark)" srcset="img/screens.png" />\n'
            f'    <img width="{width}" src="img/screens-light.png" alt="{alt}" />\n  </picture>\n  <br />\n  <sub>{links}</sub>\n</div>')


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


def build(config: dict, lang: str, template: str, data: Data) -> str:
    out = template
    blocks = {"LATEST": render_latest(config, lang, data), "SHOTS": render_shots(config, data, lang), "FEATURED": render_featured(config, lang, data), "MORE": render_groups(config, lang, data)}
    for name, content in blocks.items():
        if f"<!-- {name}:START -->" in out:  # a template may omit a block
            out = fill_block(out, name, content)
    return out


# ── CLI ─────────────────────────────────────────────────────────────────────
def read_text(path: Path) -> str:
    return path.read_bytes().decode("utf-8") if path.exists() else ""


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    parser.add_argument("--check", action="store_true", help="exit 1 if a generated file is out of date, do not write")
    args = parser.parse_args()
    root = Path(args.root)
    config = json.loads((root / "profile.config.json").read_text(encoding="utf-8"))
    data = collect(config, Api(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN")))

    stale = False
    for out in config["outputs"]:
        lang = out["lang"]
        template = read_text(root / out["template"])
        newline = "\r\n" if "\r\n" in template else "\n"
        files = {out["target"]: build(config, lang, template.replace("\r\n", "\n"), data).replace("\n", newline), out["stats"]: render_stats_svg(config, lang, data)}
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
    return 1 if (stale and args.check) else 0


if __name__ == "__main__":
    sys.exit(main())
