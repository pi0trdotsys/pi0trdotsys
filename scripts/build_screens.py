#!/usr/bin/env python3
"""Compose the screenshot strip (img/screens.png dark frame, img/screens-light.png light frame) from the apps' own repos.

One image instead of five side by side: it never wraps, scales down on phones and gets equal
heights, rounded corners and a thin frame (a light and a dark variant, picked by the page's colour scheme).
It also reports screenshots that are much older than the app's latest release. Source files and order come from "screenshots" (first strip) and "screenshot_groups" (more strips, img/screens-2.png ...) in
profile.config.json. Needs Pillow. Usage: python scripts/build_screens.py [--root DIR]
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from datetime import datetime

from PIL import Image, ImageDraw

from ghapi import Api, KeyedCache, RateLimited, CACHE_FILE

HEIGHT = 600      # every screenshot is scaled to this height
RADIUS = 38       # corner radius in output pixels
BORDER = 3        # frame width
DARK_FRAME, LIGHT_FRAME = (60, 56, 54, 255), (208, 215, 222, 255)  # gruvbox bg2 / GitHub light border
FRAMES = {"screens.png": DARK_FRAME, "screens-light.png": LIGHT_FRAME}  # first strip
STALE_DAYS = 60
GAP, PAD = 30, 18
SS = 4            # supersampling for smooth corners


def strips(config: dict) -> list[tuple[dict[str, tuple[int, int, int, int]], list[dict]]]:
    """All strips: "screenshots" is the first (screens.png), every entry of "screenshot_groups" adds one (screens-2.png, ...).

    Keep in step with strip_files() in build_readme.py."""
    lists = [config.get("screenshots", [])] + [g.get("shots", []) for g in config.get("screenshot_groups", [])]
    out = []
    for i, shots in enumerate(lists, 1):
        suffix = "" if i == 1 else f"-{i}"
        out.append(({f"screens{suffix}.png": DARK_FRAME, f"screens{suffix}-light.png": LIGHT_FRAME}, shots))
    return out


def fetch(owner: str, repo: str, branch: str, path: str) -> Image.Image | None:
    url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "profile-readme-builder"}), timeout=30) as resp:
            return Image.open(io.BytesIO(resp.read())).convert("RGBA")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"::warning::screenshot {repo}/{path}: {exc}", file=sys.stderr)
        return None


def rounded(img: Image.Image, frame: tuple[int, int, int, int]) -> Image.Image:
    """Scale to HEIGHT, round the corners and add a frame."""
    w = round(img.width * HEIGHT / img.height)
    img = img.resize((w, HEIGHT), Image.LANCZOS)
    mask = Image.new("L", (w * SS, HEIGHT * SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * SS - 1, HEIGHT * SS - 1), RADIUS * SS, fill=255)
    outer = mask.resize((w, HEIGHT), Image.LANCZOS)
    inner = Image.new("L", (w * SS, HEIGHT * SS), 0)
    ImageDraw.Draw(inner).rounded_rectangle((BORDER * SS, BORDER * SS, (w - BORDER) * SS - 1, (HEIGHT - BORDER) * SS - 1), (RADIUS - BORDER) * SS, fill=255)
    inner = inner.resize((w, HEIGHT), Image.LANCZOS)
    out = Image.new("RGBA", (w, HEIGHT), frame)
    out.paste(img, (0, 0), inner)
    out.putalpha(outer)
    return out


def compose(shots: list[Image.Image], frame: tuple[int, int, int, int]) -> Image.Image:
    tiles = [rounded(s, frame) for s in shots]
    width = PAD * 2 + sum(t.width for t in tiles) + GAP * (len(tiles) - 1)
    canvas = Image.new("RGBA", (width, HEIGHT + PAD * 2), (0, 0, 0, 0))
    x = PAD
    for t in tiles:
        canvas.alpha_composite(t, (x, PAD))
        x += t.width + GAP
    return canvas


def days_between(older: str, newer: str) -> int:
    parse = lambda s: datetime.fromisoformat(s.replace("Z", "+00:00"))  # noqa: E731
    return (parse(newer) - parse(older)).days


def is_stale(image_date: str, app_date: str, limit: int = STALE_DAYS) -> bool:
    """True when the app moved on more than `limit` days after the screenshot was committed."""
    return days_between(image_date, app_date) > limit


def freshness(config: dict, api: Api, cache: KeyedCache | None = None) -> list[str]:
    """One line per screenshot that lags more than STALE_DAYS behind the app's latest release (or last push).

    The dates only change when the repo is pushed to, so they are cached by pushed_at (shared with build_readme.py);
    a warm cache makes this check cost the one repo-list request."""
    owner, problems = config["owner"], []
    try:
        repos = api.get(f"/users/{owner}/repos?per_page=100&type=owner")
    except RateLimited:
        raise
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        print(f"::warning::freshness check skipped: {exc}", file=sys.stderr)
        return problems
    pushed = {r["name"]: r.get("pushed_at") for r in repos}

    def dates(s: dict):
        image = api.get(f"/repos/{owner}/{s['repo']}/commits?path={s['path']}&per_page=1")[0]["commit"]["committer"]["date"]
        releases = [r for r in api.get(f"/repos/{owner}/{s['repo']}/releases?per_page=5") if not r.get("draft")]
        return [image, releases[0]["published_at"] if releases else pushed[s["repo"]]]

    for s in [s for _, shots in strips(config) for s in shots]:
        try:
            image, app = api.cached(cache, "screen_dates", f"{s['repo']}/{s['path']}", pushed.get(s["repo"]), lambda: dates(s), None) or (None, None)
        except RateLimited:
            raise
        except (urllib.error.URLError, TimeoutError, IndexError, KeyError, ValueError, TypeError) as exc:
            print(f"::warning::freshness check for {s['repo']} skipped: {exc}", file=sys.stderr)
            continue
        if image and app and is_stale(image, app):
            problems.append(f"{s['repo']}/{s['path']}: screenshot from {image[:10]}, app updated {app[:10]} ({days_between(image, app)} days later)")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    root = Path(parser.parse_args().root)
    config = json.loads((root / "profile.config.json").read_text(encoding="utf-8"))
    branch = config.get("screenshot_branch", "main")
    for frames, entries in strips(config):
        shots = [im for s in entries if (im := fetch(config["owner"], s["repo"], branch, s["path"]))]
        if not shots:
            print(f"no screenshots fetched for {', '.join(frames)}; images left untouched")
            continue
        for name, frame in frames.items():
            target = root / "img" / name
            new = io.BytesIO()
            compose(shots, frame).save(new, "PNG", optimize=True)
            if target.exists() and target.read_bytes() == new.getvalue():
                print(f"img/{name} is up to date")
            else:
                target.write_bytes(new.getvalue())
                print(f"img/{name} updated ({len(new.getvalue()) // 1024} KiB, {len(shots)} screenshots)")
    lite = os.environ.get("GITHUB_EVENT_NAME") == "pull_request"  # a pull request only validates: cached answers only
    api = Api(os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN"), lite=lite)
    cache = KeyedCache(root / CACHE_FILE)
    left = api.rate_limit_remaining()
    stale: list[str] = []
    if left is not None and left < 250:
        print(f"::warning::freshness check skipped: only {left} API requests left in this window")
    else:
        try:
            stale = freshness(config, api, cache)
        except RateLimited as exc:
            print(f"::warning::freshness check stopped: {exc}")
    if not lite and cache.save():
        print(f"{CACHE_FILE} updated")
    print(api.summary())
    for line in stale:
        print(f"::warning::stale screenshot - {line}")
    summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary and stale:
        with open(summary, "a", encoding="utf-8") as fh:
            fh.write("### Stale screenshots\n\n" + "\n".join(f"- {line}" for line in stale) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
