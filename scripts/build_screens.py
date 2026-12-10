#!/usr/bin/env python3
"""Compose the screenshot strip (img/screens.png) from the apps' own repos.

One image instead of five side by side: it never wraps, scales down on phones and gets equal
heights, rounded corners and a thin frame. Source files and order come from "screenshots" in
profile.config.json. Needs Pillow. Usage: python scripts/build_screens.py [--root DIR]
"""

from __future__ import annotations

import argparse
import io
import json
import sys
import urllib.error
import urllib.request
from pathlib import Path

from PIL import Image, ImageDraw

HEIGHT = 600      # every screenshot is scaled to this height
RADIUS = 38       # corner radius in output pixels
BORDER = 3        # frame width
FRAME = (60, 56, 54, 255)  # gruvbox bg2, readable on light and dark pages
GAP, PAD = 30, 18
SS = 4            # supersampling for smooth corners


def fetch(owner: str, repo: str, branch: str, path: str) -> Image.Image | None:
    url = f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{path}"
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "profile-readme-builder"}), timeout=30) as resp:
            return Image.open(io.BytesIO(resp.read())).convert("RGBA")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"::warning::screenshot {repo}/{path}: {exc}", file=sys.stderr)
        return None


def rounded(img: Image.Image) -> Image.Image:
    """Scale to HEIGHT, round the corners and add a frame."""
    w = round(img.width * HEIGHT / img.height)
    img = img.resize((w, HEIGHT), Image.LANCZOS)
    mask = Image.new("L", (w * SS, HEIGHT * SS), 0)
    ImageDraw.Draw(mask).rounded_rectangle((0, 0, w * SS - 1, HEIGHT * SS - 1), RADIUS * SS, fill=255)
    outer = mask.resize((w, HEIGHT), Image.LANCZOS)
    inner = Image.new("L", (w * SS, HEIGHT * SS), 0)
    ImageDraw.Draw(inner).rounded_rectangle((BORDER * SS, BORDER * SS, (w - BORDER) * SS - 1, (HEIGHT - BORDER) * SS - 1), (RADIUS - BORDER) * SS, fill=255)
    inner = inner.resize((w, HEIGHT), Image.LANCZOS)
    out = Image.new("RGBA", (w, HEIGHT), FRAME)
    out.paste(img, (0, 0), inner)
    out.putalpha(outer)
    return out


def compose(shots: list[Image.Image]) -> Image.Image:
    tiles = [rounded(s) for s in shots]
    width = PAD * 2 + sum(t.width for t in tiles) + GAP * (len(tiles) - 1)
    canvas = Image.new("RGBA", (width, HEIGHT + PAD * 2), (0, 0, 0, 0))
    x = PAD
    for t in tiles:
        canvas.alpha_composite(t, (x, PAD))
        x += t.width + GAP
    return canvas


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(Path(__file__).resolve().parent.parent))
    root = Path(parser.parse_args().root)
    config = json.loads((root / "profile.config.json").read_text(encoding="utf-8"))
    branch = config.get("screenshot_branch", "main")
    shots = [im for s in config.get("screenshots", []) if (im := fetch(config["owner"], s["repo"], branch, s["path"]))]
    if not shots:
        print("no screenshots fetched; img/screens.png left untouched")
        return 0
    target = root / "img" / "screens.png"
    new = io.BytesIO()
    compose(shots).save(new, "PNG", optimize=True)
    if target.exists() and target.read_bytes() == new.getvalue():
        print("img/screens.png is up to date")
    else:
        target.write_bytes(new.getvalue())
        print(f"img/screens.png updated ({len(new.getvalue()) // 1024} KiB, {len(shots)} screenshots)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
