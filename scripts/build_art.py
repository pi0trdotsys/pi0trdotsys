"""Generated artwork for the profile: project cards, live terminal, typing tagline, activity chart.

Everything is plain SVG text built from account data (see build_readme.py). Pillow is optional and
only used to embed small screenshot thumbnails in the cards; without it cards get a placeholder banner.
"""

from __future__ import annotations

import base64
import io
import re
import sys
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from xml.sax.saxutils import escape

FONT = '"Segoe UI", "Helvetica Neue", Helvetica, Arial, sans-serif'
MONO = '"Fira Code", "DejaVu Sans Mono", "Cascadia Mono", Consolas, Menlo, monospace'
BG, EDGE, TEXT, DIM, ORANGE, GREEN, YELLOW = "#282828", "#3c3836", "#ebdbb2", "#a89984", "#fe8019", "#b8bb26", "#fabd2f"

CARD_W, CARD_H, BANNER_H = 400, 256, 100
PORTRAIT_BOX = (120, 216)  # thumbnail box of a portrait card (right side)


def q(text: str) -> str:
    return escape(text, {'"': "&quot;"})


def wrap(text: str, width: int, max_lines: int) -> list[str]:
    """Greedy word wrap; the last line ends with an ellipsis when the text does not fit."""
    lines: list[str] = []
    current = ""
    for word in text.split():
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = lines[-1][: max(0, width - 1)].rstrip(" ,.;:-") + "…"
    return lines


def relative_days(iso: str, today: date) -> str:
    days = (today - datetime.fromisoformat(iso.replace("Z", "+00:00")).date()).days
    return "today" if days <= 0 else "yesterday" if days == 1 else f"{days} days ago"


# ── thumbnails (Pillow optional) ────────────────────────────────────────────
def thumbnail(raw: bytes, portrait_box: tuple[int, int] = PORTRAIT_BOX, wide_box: tuple[int, int] = (CARD_W, BANNER_H)) -> tuple[str, str] | None:
    """(data URI, 'portrait' | 'wide') for a screenshot, or None when Pillow is missing or the bytes are not an image."""
    try:
        from PIL import Image
    except ImportError:
        return None
    try:
        img = Image.open(io.BytesIO(raw)).convert("RGB")
    except Exception:  # noqa: BLE001 - any decoder error means "no thumbnail"
        return None
    kind = "portrait" if img.width / img.height < 0.9 else "wide"
    w, h = portrait_box if kind == "portrait" else wide_box
    w, h = w * 2, h * 2  # 2x for sharp rendering
    scale = max(w / img.width, h / img.height)
    resized = img.resize((max(w, round(img.width * scale)), max(h, round(img.height * scale))), Image.LANCZOS)
    left = (resized.width - w) // 2
    top = 0 if kind == "portrait" else (resized.height - h) // 2
    buf = io.BytesIO()
    resized.crop((left, top, left + w, top + h)).save(buf, "JPEG", quality=82, optimize=True)
    return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode("ascii"), kind


def fetch_bytes(url: str) -> bytes | None:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "profile-readme-builder"}), timeout=30) as resp:
            return resp.read()
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        print(f"::warning::{url}: {exc}", file=sys.stderr)
        return None


# ── project card ────────────────────────────────────────────────────────────
def plain(text: str) -> str:
    """Card text is plain: drop markdown emphasis and turn [label](url) into label."""
    return re.sub(r"\*+", "", re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text))


def card_svg(name: str, text: str, stack: str, release: dict | None, pushed: str | None, thumb: tuple[str, str] | None, updated_label: str, no_release_label: str, asset: str | None = None) -> str:
    portrait = bool(thumb and thumb[1] == "portrait")
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{CARD_W + 16}" height="{CARD_H + 16}" viewBox="0 0 {CARD_W + 16} {CARD_H + 16}" role="img" aria-label="{q(name)}">',
           f'<title>{q(name)}</title>',
           f'<style>text{{font-family:{FONT}}}</style>',
           '<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#32302f"/><stop offset="1" stop-color="#1d2021"/></linearGradient>',
           f'<linearGradient id="fade" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="{BG}" stop-opacity="0"/><stop offset="1" stop-color="{BG}"/></linearGradient>',
           f'<clipPath id="card"><rect width="{CARD_W}" height="{CARD_H}" rx="14"/></clipPath>',
           f'<clipPath id="ph"><rect x="{CARD_W - 12 - PORTRAIT_BOX[0]}" y="12" width="{PORTRAIT_BOX[0]}" height="{PORTRAIT_BOX[1]}" rx="12"/></clipPath></defs>',
           f'<g transform="translate(8 8)"><g clip-path="url(#card)"><rect width="{CARD_W}" height="{CARD_H}" fill="{BG}"/>']
    if portrait:
        x = CARD_W - 12 - PORTRAIT_BOX[0]
        out.append(f'<image href="{thumb[0]}" x="{x}" y="12" width="{PORTRAIT_BOX[0]}" height="{PORTRAIT_BOX[1]}" preserveAspectRatio="xMidYMin slice" clip-path="url(#ph)"/>')
        out.append(f'<rect x="{x}" y="12" width="{PORTRAIT_BOX[0]}" height="{PORTRAIT_BOX[1]}" rx="12" fill="none" stroke="{EDGE}" stroke-width="2"/>')
        top, text_w, desc_w, desc_lines = 0, 248, 40, 5
    else:
        if thumb:
            out.append(f'<image href="{thumb[0]}" width="{CARD_W}" height="{BANNER_H}" preserveAspectRatio="xMidYMid slice"/>')
            out.append(f'<rect y="{BANNER_H - 28}" width="{CARD_W}" height="28" fill="url(#fade)"/>')
        else:  # placeholder banner: gradient, diagonal lines and a big monogram
            out.append(f'<rect width="{CARD_W}" height="{BANNER_H}" fill="url(#g)"/>')
            out.append(f'<g stroke="{ORANGE}" stroke-opacity=".10" stroke-width="2">' + "".join(f'<path d="M{i} {BANNER_H}L{i + BANNER_H} 0"/>' for i in range(-BANNER_H, CARD_W, 22)) + "</g>")
            out.append(f'<text x="{CARD_W // 2}" y="{BANNER_H // 2 + 26}" text-anchor="middle" font-size="76" font-weight="800" fill="{ORANGE}" fill-opacity=".85">{q(name[:1].upper())}</text>')
        top, text_w, desc_w, desc_lines = BANNER_H + 6, 360, 60, 2
    y = top + 36
    out.append(f'<text x="20" y="{y}" font-size="19" font-weight="700" fill="{ORANGE}">{q(name[:30])}</text>')
    out.append(f'<text x="20" y="{y + 20}" font-size="11" fill="{GREEN}">{q(stack[:48])}</text>')
    for i, line in enumerate(wrap(plain(text), desc_w, desc_lines)):
        out.append(f'<text x="20" y="{y + 44 + i * 17}" font-size="12" fill="{TEXT}">{q(line)}</text>')
    fy = CARD_H - 16
    when = f"{updated_label} {(pushed or (release or {}).get('published') or '')[:10]}".strip()
    if release:
        tag = release["tag"][:18]
        pw = 8 * len(tag) * 0.78 + 18
        out.append(f'<rect x="20" y="{fy - 14}" width="{pw:.0f}" height="20" rx="10" fill="{EDGE}"/><text x="{20 + pw / 2:.0f}" y="{fy}" text-anchor="middle" font-size="11" font-weight="600" fill="{YELLOW}">{q(tag)}</text>')
        out.append(f'<text x="{20 + pw + 10:.0f}" y="{fy}" font-size="11" fill="{DIM}">{q(when)}</text>')
    else:
        out.append(f'<text x="20" y="{fy}" font-size="11" fill="{DIM}">{q(no_release_label + " · " + when if pushed else no_release_label)}</text>')
    if asset:  # download available: a green pill at the right edge of the footer
        aw = 12 * len(asset) * 0.62 + 18
        out.append(f'<rect x="{CARD_W - 20 - aw:.0f}" y="{fy - 14}" width="{aw:.0f}" height="20" rx="10" fill="none" stroke="{GREEN}" stroke-width="1.5"/><text x="{CARD_W - 20 - aw / 2:.0f}" y="{fy}" text-anchor="middle" font-size="11" font-weight="700" fill="{GREEN}">{q(asset)}</text>')
    out.append(f'</g><rect x="1" y="1" width="{CARD_W - 2}" height="{CARD_H - 2}" rx="13" fill="none" stroke="{EDGE}" stroke-width="2"/></g></svg>')
    return "\n".join(out) + "\n"


# ── project of the week ────────────────────────────────────────────────────
SPOT_W, SPOT_H = 840, 316
SPOT_BOX = {"portrait": (168, 292), "wide": (380, 292)}


def spotlight_svg(name: str, text: str, stack: str, release: dict | None, pushed: str | None, thumb: tuple[str, str] | None, updated_label: str, no_release_label: str, asset: str | None = None) -> str:
    """Wide card for the project of the week: big thumbnail on the left, large text on the right."""
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{SPOT_W}" height="{SPOT_H}" viewBox="0 0 {SPOT_W} {SPOT_H}" role="img" aria-label="{q(name)}">',
           f'<title>{q(name)}</title>', f'<style>text{{font-family:{FONT}}}</style>',
           f'<defs><linearGradient id="g" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#32302f"/><stop offset="1" stop-color="#1d2021"/></linearGradient>',
           f'<clipPath id="card"><rect width="{SPOT_W}" height="{SPOT_H}" rx="16"/></clipPath></defs>',
           f'<g clip-path="url(#card)"><rect width="{SPOT_W}" height="{SPOT_H}" fill="{BG}"/>']
    x = 24
    if thumb:
        bw, bh = SPOT_BOX[thumb[1]]
        out.append(f'<clipPath id="th"><rect x="{x}" y="12" width="{bw}" height="{bh}" rx="12"/></clipPath>')
        out.append(f'<image href="{thumb[0]}" x="{x}" y="12" width="{bw}" height="{bh}" preserveAspectRatio="xMidYMin slice" clip-path="url(#th)"/>')
        out.append(f'<rect x="{x}" y="12" width="{bw}" height="{bh}" rx="12" fill="none" stroke="{EDGE}" stroke-width="2"/>')
        x += bw + 28
    else:
        out.append(f'<rect width="190" height="{SPOT_H}" fill="url(#g)"/><text x="95" y="{SPOT_H // 2 + 36}" text-anchor="middle" font-size="110" font-weight="800" fill="{ORANGE}" fill-opacity=".85">{q(name[:1].upper())}</text>')
        x = 214
    out.append(f'<text x="{x}" y="86" font-size="32" font-weight="700" fill="{ORANGE}">{q(name[:28])}</text>')
    out.append(f'<text x="{x}" y="112" font-size="13" fill="{GREEN}">{q(stack[:70])}</text>')
    width = max(30, (SPOT_W - x - 24) // 8)
    for i, line in enumerate(wrap(plain(text), width, 5)):
        out.append(f'<text x="{x}" y="{150 + i * 24}" font-size="15" fill="{TEXT}">{q(line)}</text>')
    fy = SPOT_H - 26
    when = f"{updated_label} {(pushed or (release or {}).get('published') or '')[:10]}".strip()
    cx = x
    if release:
        tag = release["tag"][:22]
        pw = 9 * len(tag) * 0.8 + 22
        out.append(f'<rect x="{cx}" y="{fy - 16}" width="{pw:.0f}" height="24" rx="12" fill="{EDGE}"/><text x="{cx + pw / 2:.0f}" y="{fy}" text-anchor="middle" font-size="13" font-weight="600" fill="{YELLOW}">{q(tag)}</text>')
        cx += pw + 10
    if asset:
        aw = 13 * len(asset) * 0.62 + 22
        out.append(f'<rect x="{cx:.0f}" y="{fy - 16}" width="{aw:.0f}" height="24" rx="12" fill="none" stroke="{GREEN}" stroke-width="1.5"/><text x="{cx + aw / 2:.0f}" y="{fy}" text-anchor="middle" font-size="13" font-weight="700" fill="{GREEN}">{q(asset)}</text>')
        cx += aw + 14
    out.append(f'<text x="{cx:.0f}" y="{fy}" font-size="13" fill="{DIM}">{q((no_release_label + " · " + when) if not release and pushed else when)}</text>')
    out.append(f'</g><rect x="1" y="1" width="{SPOT_W - 2}" height="{SPOT_H - 2}" rx="15" fill="none" stroke="{EDGE}" stroke-width="2"/></svg>')
    return "\n".join(out) + "\n"


# ── live terminal ───────────────────────────────────────────────────────────
def terminal_facts(kind: str, repos: int, released: int, latest: str, last_push: str) -> str:
    """The animated fact rows for the fastfetch window; 'wide' is the 860 px terminal, 'compact' the phone one."""
    wide = kind == "wide"
    x, y0, pad, limit = (230, 138, 10, 46) if wide else (20, 236, 9, 32)
    rows = [
        ("OS", "Linux, Debian-flavoured, TTY first" if wide else "Linux, Debian-flavoured", "fg"),
        ("Host", "Raspberry Pi 4, Lenovo Yoga 11e, ThinkPad" if wide else "Raspberry Pi 4, ThinkPad", "fg"),
        ("Uptime", f"last push {last_push}", "fg"),
        ("Langs", "Kotlin, Python, TypeScript, C, VHDL" if wide else "Kotlin, Python, TS, C", "fg"),
        ("Repos", f"{repos} public, {released} with releases" if wide else f"{repos} public, {released} released", "fg"),
        ("Latest", latest, "org b"),
        ("Pair", "Claude Code", "org b"),
    ]
    out = []
    for i, (label, value, cls) in enumerate(rows):
        out.append(f'  <g class="fd" style="animation-delay:{2.1 + i * 0.3:.1f}s">\n    <text x="{x}" y="{y0 + i * 20}"><tspan class="grn b">{q(label.ljust(pad))}</tspan><tspan class="{cls}">{q(value[:limit])}</tspan></text>\n  </g>')
    return "\n".join(out)


def fill_terminal(template: str, kind: str, **facts) -> str:
    if "<!--FACTS-->" not in template:
        raise ValueError("terminal template has no <!--FACTS--> marker")
    return template.replace("<!--FACTS-->", terminal_facts(kind, **facts))


# ── typing tagline ──────────────────────────────────────────────────────────
def tagline_svg(roles: list[str], slot: float = 3.4, width: int = 860, height: int = 44) -> str:
    """Typewriter that cycles through roles; pure CSS, so it also works inside an <img>."""
    n, total, cw = len(roles), slot * len(roles), 12.0
    css, groups = [], []
    for i, role in enumerate(roles):
        s, typed, shown = i / n * 100, 0.32 / n * 100, 0.94 / n * 100  # percent: start, typing length, end of visibility
        full = (len(role) + 2) * cw
        x0 = (width - full) / 2
        css.append(f"@keyframes v{i}{{0%,{s:.3f}%{{opacity:0}}{s + 0.01:.3f}%,{s + shown:.3f}%{{opacity:1}}{s + shown + 0.01:.3f}%,100%{{opacity:0}}}}")
        css.append(f"@keyframes w{i}{{0%,{s:.3f}%{{transform:scaleX(0)}}{s + typed:.3f}%,100%{{transform:scaleX(1)}}}}")
        css.append(f"@keyframes k{i}{{0%,{s:.3f}%{{transform:translateX(0)}}{s + typed:.3f}%,100%{{transform:translateX({len(role) * cw:.0f}px)}}}}")
        steps = f"steps({max(1, len(role))})"
        groups.append(
            f'<clipPath id="c{i}"><rect class="w" style="animation:w{i} {total:.1f}s {steps} infinite" x="{x0 + 2 * cw:.1f}" y="6" width="{len(role) * cw:.1f}" height="30"/></clipPath>'
            f'<g class="r{" r0" if i == 0 else ""}" style="animation:v{i} {total:.1f}s linear infinite"><text x="{x0:.1f}" y="29" class="p">&gt;</text>'
            f'<text x="{x0 + 2 * cw:.1f}" y="29" class="t" clip-path="url(#c{i})">{q(role)}</text>'
            f'<rect class="k" style="animation:k{i} {total:.1f}s {steps} infinite" x="{x0 + 2 * cw:.1f}" y="10" width="9" height="22" fill="{TEXT}" opacity=".85"/></g>')
    style = (f'text{{font-family:{MONO};font-size:20px;white-space:pre}}.p{{fill:{ORANGE};font-weight:700}}.t{{fill:{TEXT}}}.r{{opacity:0}}' + "".join(css)
             + "@media (prefers-reduced-motion: reduce){.r,.w,.k{animation:none!important}.r{opacity:0}.r0{opacity:1}.w{transform:none}.k{display:none}}")
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" role="img" aria-label="{q(", ".join(roles))}">\n'
            f'<title>{q(", ".join(roles))}</title>\n<style>{style}</style>\n' + "\n".join(groups) + "\n</svg>\n")


# ── activity chart ──────────────────────────────────────────────────────────
def weekly_counts(dates: list[str], today: date, weeks: int = 52) -> list[int]:
    """Number of ISO dates per week for the last `weeks` weeks, oldest first; the last bucket ends today."""
    counts = [0] * weeks
    for d in dates:
        age = (today - date.fromisoformat(d[:10])).days
        if 0 <= age < weeks * 7:
            counts[weeks - 1 - age // 7] += 1
    return counts


def activity_svg(commit_dates: list[str], release_dates: list[str], today: date, title: str, commits_label: str, releases_label: str) -> str:
    weeks = 52
    commits, releases = weekly_counts(commit_dates, today, weeks), weekly_counts(release_dates, today, weeks)
    peak = max(commits) ** 0.5 or 1  # square-root scale: one huge week must not flatten the rest
    bw, gap, x0, base, top = 10.0, 2.5, 24.0, 118.0, 46.0
    out = ['<svg xmlns="http://www.w3.org/2000/svg" width="700" height="170" viewBox="0 0 700 170" role="img" aria-labelledby="t">',
           f'<title id="t">{q(title)}</title>', f'<style>text{{font-family:{FONT}}}</style>',
           f'<rect x="1" y="1" width="698" height="168" rx="10" fill="{BG}" stroke="{EDGE}" stroke-width="2"/>',
           f'<text x="24" y="30" font-size="16" font-weight="600" fill="{YELLOW}">{q(title)}</text>',
           f'<text x="676" y="30" text-anchor="end" font-size="12" fill="{DIM}"><tspan fill="{ORANGE}" font-weight="700">{sum(commits)}</tspan> {q(commits_label)}   <tspan fill="{GREEN}" font-weight="700">{sum(releases)}</tspan> {q(releases_label)}</text>']
    for i, c in enumerate(commits):
        h = (base - top) * (c ** 0.5) / peak
        x = x0 + i * (bw + gap)
        out.append(f'<rect x="{x:.1f}" y="{base - max(h, 2):.1f}" width="{bw}" height="{max(h, 2):.1f}" rx="2" fill="{ORANGE}" fill-opacity="{0.3 + 0.7 * (c ** 0.5) / peak:.2f}"/>')
        if releases[i]:
            out.append(f'<circle cx="{x + bw / 2:.1f}" cy="{base - max(h, 2) - 7:.1f}" r="3.5" fill="{GREEN}"/>')
    last_month = None
    for i in range(weeks):
        d = today - timedelta(days=(weeks - 1 - i) * 7)
        if d.month != last_month and d.day <= 7:
            out.append(f'<text x="{x0 + i * (bw + gap):.1f}" y="140" font-size="11" fill="{DIM}">{d.strftime("%b")}</text>')
        last_month = d.month
    out.append("</svg>")
    return "\n".join(out) + "\n"


# ── DevOps: CI health tiles and the delivery / self-hosting diagram ─────────
def ci_health_svg(title: str, tiles: list[tuple[str, str, str]]) -> str:
    """tiles: (value, caption, colour). One row of big numbers."""
    n = max(len(tiles), 1)
    w = 700
    inner = (w - 48) / n
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="150" viewBox="0 0 {w} 150" role="img" aria-labelledby="t">',
           f'<title id="t">{q(title)}</title>', f'<style>text{{font-family:{FONT}}}</style>',
           f'<rect x="1" y="1" width="{w - 2}" height="148" rx="10" fill="{BG}" stroke="{EDGE}" stroke-width="2"/>',
           f'<text x="24" y="30" font-size="16" font-weight="600" fill="{YELLOW}">{q(title)}</text>']
    for i, (value, caption, colour) in enumerate(tiles):
        cx = 24 + inner * i + inner / 2
        out.append(f'<text x="{cx:.0f}" y="88" text-anchor="middle" font-size="34" font-weight="700" fill="{colour}">{q(value)}</text>')
        for j, line in enumerate(wrap(caption, 16, 2)):
            out.append(f'<text x="{cx:.0f}" y="{111 + j * 15}" text-anchor="middle" font-size="12" fill="{DIM}">{q(line)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def trend_svg(title: str, desc: str, series: list[dict], empty: str, note: str) -> str:
    """Line chart over time. series: {"name", "colour", "points": [(iso_date, percent, reconstructed)]}.

    Fewer than two distinct dates in total: a friendly "collecting data" message instead of a chart. Segments that touch a
    reconstructed point are dashed, so the chart never pretends to know more than it does."""
    w, h = 700, 230
    series = [s for s in series if s["points"]]
    dates = sorted({d for s in series for d, _, _ in s["points"]})
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="t d">',
            f'<title id="t">{q(title)}</title>', f'<desc id="d">{q(desc)}</desc>', f'<style>text{{font-family:{FONT}}}</style>',
            f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="10" fill="{BG}" stroke="{EDGE}" stroke-width="2"/>',
            f'<text x="24" y="30" font-size="16" font-weight="600" fill="{YELLOW}">{q(title)}</text>']
    if len(dates) < 2:
        head.append(f'<text x="{w / 2:.0f}" y="{h / 2 + 8:.0f}" text-anchor="middle" font-size="15" fill="{DIM}">{q(empty)}</text>')
        return "\n".join(head + ["</svg>"]) + "\n"
    left, right, top, bottom = 56, 150, 52, 186  # plot box; the right margin holds the latest-value labels
    values = [v for s in series for _, v, _ in s["points"]]
    lo = max(0, int((min(values) - 5) // 10 * 10))
    hi = 100
    d0 = date.fromisoformat(dates[0])
    span = max((date.fromisoformat(dates[-1]) - d0).days, 1)
    px = lambda iso: left + (w - left - right) * (date.fromisoformat(iso) - d0).days / span
    py = lambda v: bottom - (bottom - top) * (v - lo) / (hi - lo)
    out = head
    for tick in (lo, (lo + hi) // 2, hi):
        out.append(f'<line x1="{left}" y1="{py(tick):.1f}" x2="{w - right}" y2="{py(tick):.1f}" stroke="{EDGE}" stroke-width="1"/>')
        out.append(f'<text x="{left - 8}" y="{py(tick) + 4:.1f}" text-anchor="end" font-size="11" fill="{DIM}">{tick}%</text>')
    out.append(f'<text x="{left}" y="{bottom + 18}" font-size="11" fill="{DIM}">{q(dates[0])}</text>')
    out.append(f'<text x="{w - right}" y="{bottom + 18}" text-anchor="end" font-size="11" fill="{DIM}">{q(dates[-1])}</text>')
    legend_y = 78
    dashed = False
    for s in series:
        pts = sorted(s["points"])
        for (da, va, ra), (db, vb, rb) in zip(pts, pts[1:]):
            dash = ra or rb
            dashed = dashed or dash
            out.append(f'<line x1="{px(da):.1f}" y1="{py(va):.1f}" x2="{px(db):.1f}" y2="{py(vb):.1f}" stroke="{s["colour"]}" stroke-width="2.2" stroke-linecap="round"' + (' stroke-dasharray="4 4"' if dash else "") + "/>")
        for d_, v_, r_ in pts:
            if len(pts) <= 40 or d_ == pts[-1][0]:
                out.append(f'<circle cx="{px(d_):.1f}" cy="{py(v_):.1f}" r="{3.2 if d_ == pts[-1][0] else 2}" fill="{BG if r_ else s["colour"]}" stroke="{s["colour"]}" stroke-width="1.5"/>')
        out.append(f'<text x="{w - right + 12}" y="{legend_y}" font-size="22" font-weight="700" fill="{s["colour"]}">{pts[-1][1]:g}%</text>')
        for j, line in enumerate(wrap(s["name"], 20, 2)):
            out.append(f'<text x="{w - right + 12}" y="{legend_y + 17 + j * 14}" font-size="11" fill="{DIM}">{q(line)}</text>')
        legend_y += 66
    if dashed:
        out.append(f'<text x="{w - 24}" y="{h - 12}" text-anchor="end" font-size="11" fill="{DIM}">{q(note)}</text>')
    out.append("</svg>")
    return "\n".join(out) + "\n"


def homelab_svg(title: str, desc: str, summary: str, cards: list[dict], private_label: str, private: list[str], note: str) -> str:
    """One tile for everything I host. cards: public services in two columns (an odd last card spans the full width), each
    {name, text, stack, tag, colour, status, coverage}; status and coverage are optional: a service without a probe shows a grey dot
    and no status line. private: names only, as chips below."""
    w, cw, ch, gap = 700, 326, 106, 12
    top = 66
    rows = (len(cards) + 1) // 2
    compact_last = len(cards) % 2 == 1 and not cards[-1].get("status")  # a lone full-width card with no status line needs less height
    last_h = 64 + 15 * len(wrap(cards[-1]["text"], 104, 2)) if compact_last else ch
    y = top + (rows - 1) * (ch + gap) + last_h + gap if cards else top
    out = []
    chips, cx, cy = [], 24, y + 30
    for name in private:
        pw = round(7.0 * len(name) + 24)
        if cx + pw > w - 24:
            cx, cy = 24, cy + 30
        chips.append(f'<rect x="{cx}" y="{cy}" width="{pw}" height="22" rx="11" fill="none" stroke="{DIM}" stroke-width="1.3"/>'
                     f'<text x="{cx + pw / 2:.0f}" y="{cy + 15}" text-anchor="middle" font-size="12" fill="{DIM}">{q(name)}</text>')
        cx += pw + 8
    if private:
        out.append(f'<text x="24" y="{y + 18}" font-size="12" font-weight="700" fill="{DIM}" letter-spacing="1.5">{q(private_label.upper())}</text>')
        out += chips
    h = ((cy + 22) if private else y) + 34
    head = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" role="img" aria-labelledby="t d">',
            f'<title id="t">{q(title)}</title>', f'<desc id="d">{q(desc)}</desc>', f'<style>text{{font-family:{FONT}}}text.m{{font-family:{MONO}}}</style>',
            f'<rect x="1" y="1" width="{w - 2}" height="{h - 2}" rx="10" fill="{BG}" stroke="{EDGE}" stroke-width="2"/>',
            f'<text x="24" y="30" font-size="16" font-weight="600" fill="{YELLOW}">{q(title)}</text>',
            f'<text x="24" y="50" font-size="13" fill="{DIM}">{q(summary)}</text>']
    body = []
    for i, c in enumerate(cards):
        wide = i == len(cards) - 1 and len(cards) % 2 == 1  # the last card of an odd count fills the row
        x = 24 + (0 if wide else (i % 2) * (cw + 2))
        width = 2 * cw + 2 if wide else cw
        by = top + (i // 2) * (ch + gap)
        hh = last_h if wide else ch
        colour = c["colour"]
        body.append(f'<rect x="{x}" y="{by}" width="{width}" height="{hh}" rx="10" fill="{EDGE}" stroke="{colour}" stroke-width="1.2"/>')
        body.append(f'<circle cx="{x + 16}" cy="{by + 21}" r="5" fill="{colour}"/>')
        body.append(f'<text x="{x + 30}" y="{by + 26}" font-size="15" font-weight="700" fill="{TEXT}">{q(c["name"])}</text>')
        body.append(f'<text x="{x + width - 14}" y="{by + 26}" text-anchor="end" font-size="11" fill="{DIM}">{q(c["tag"])}</text>')
        for j, line in enumerate(wrap(c["text"], 104 if wide else 50, 2)):
            body.append(f'<text x="{x + 14}" y="{by + 46 + j * 15}" font-size="12" fill="{TEXT}">{q(line)}</text>')
        if c.get("status"):
            body.append(f'<text x="{x + 14}" y="{by + 80}" font-size="11" font-weight="600" fill="{colour}">{q(c["status"])}</text>')
            if c.get("coverage"):
                body.append(f'<text x="{x + width - 14}" y="{by + 80}" text-anchor="end" font-size="11" fill="{DIM}">{q(c["coverage"])}</text>')
        body.append(f'<text x="{x + 14}" y="{by + (hh - 9)}" font-size="11" fill="{DIM}" class="m">{q(wrap(c["stack"], 104 if wide else 52, 1)[0] if c.get("stack") else "")}</text>')
    foot = [f'<text x="{w - 24}" y="{h - 12}" text-anchor="end" font-size="11" fill="{DIM}">{q(note)}</text>', "</svg>"]
    return "\n".join(head + body + out + foot) + "\n"


def _box(x: float, y: float, w: float, h: float, title: str, sub: str, colour: str) -> list[str]:
    out = [f'<rect x="{x:.0f}" y="{y:.0f}" width="{w:.0f}" height="{h:.0f}" rx="10" fill="{EDGE}" stroke="{colour}" stroke-width="1.5"/>',
           f'<text x="{x + w / 2:.0f}" y="{y + 26:.0f}" text-anchor="middle" font-size="14" font-weight="700" fill="{colour}">{q(title)}</text>']
    for j, line in enumerate(wrap(sub, max(10, int(w / 7.2)), 3)):
        out.append(f'<text x="{x + w / 2:.0f}" y="{y + 46 + j * 15:.0f}" text-anchor="middle" font-size="12" fill="{TEXT}">{q(line)}</text>')
    return out


def _arrow(x1: float, x2: float, y: float) -> str:
    return (f'<path d="M{x1:.0f} {y:.0f} H{x2 - 3:.0f}" stroke="{DIM}" stroke-width="2" fill="none"/>'
            f'<path d="M{x2 - 9:.0f} {y - 5:.0f} L{x2:.0f} {y:.0f} L{x2 - 9:.0f} {y + 5:.0f}" stroke="{DIM}" stroke-width="2" fill="none"/>')


def infra_svg(title: str, pipeline_title: str, pipeline: list[tuple[str, str]], stack_title: str, stack: list[tuple[str, str]], chips: list[str]) -> str:
    """Two lanes: how code gets from commit to a release, and how traffic reaches the self-hosted services."""
    w = 700
    colours = [ORANGE, YELLOW, GREEN, ORANGE, YELLOW, GREEN]
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="320" viewBox="0 0 {w} 320" role="img" aria-labelledby="t">',
           f'<title id="t">{q(title)}</title>', f'<style>text{{font-family:{FONT}}}</style>',
           f'<rect x="1" y="1" width="{w - 2}" height="318" rx="10" fill="{BG}" stroke="{EDGE}" stroke-width="2"/>',
           f'<text x="24" y="30" font-size="16" font-weight="600" fill="{YELLOW}">{q(title)}</text>',
           f'<text x="24" y="62" font-size="12" font-weight="700" fill="{DIM}" letter-spacing="1.5">{q(pipeline_title.upper())}</text>']
    n = max(len(pipeline), 1)
    gap = 22
    bw = (w - 48 - gap * (n - 1)) / n
    for i, (name, sub) in enumerate(pipeline):
        x = 24 + i * (bw + gap)
        out += _box(x, 72, bw, 82, name, sub, colours[i % len(colours)])
        if i < n - 1:
            out.append(_arrow(x + bw + 2, x + bw + gap, 113))
    out.append(f'<text x="24" y="188" font-size="12" font-weight="700" fill="{DIM}" letter-spacing="1.5">{q(stack_title.upper())}</text>')
    m = max(len(stack), 1)
    sw = (w - 48 - gap * (m - 1)) / m
    for i, (name, sub) in enumerate(stack):
        x = 24 + i * (sw + gap)
        out += _box(x, 198, sw, 70, name, sub, [GREEN, YELLOW, ORANGE][i % 3])
        if i < m - 1:
            out.append(_arrow(x + sw + 2, x + sw + gap, 233))
    cx = 24
    for chip in chips:
        cw = 8 * len(chip) * 0.8 + 20
        out.append(f'<rect x="{cx:.0f}" y="282" width="{cw:.0f}" height="22" rx="11" fill="none" stroke="{GREEN}" stroke-width="1.3"/><text x="{cx + cw / 2:.0f}" y="297" text-anchor="middle" font-size="12" fill="{GREEN}">{q(chip)}</text>')
        cx += cw + 8
    out.append("</svg>")
    return "\n".join(out) + "\n"


def write_if_changed(path: Path, content: str) -> bool:
    data = content.encode("utf-8")
    if path.exists() and path.read_bytes() == data:
        return False
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return True


def scorecard_badge_svg(score: float) -> str:
    """OpenSSF Scorecard badge, drawn like the shields.io "for-the-badge" ones next to it, with their colour scale."""
    value = f"{score:.1f}"
    colour = next(c for limit, c in ((2, "#e05d44"), (5, "#dfb317"), (8, "#a4a61d"), (10, "#97ca00"), (11, "#4c1")) if score < limit)
    left, text = 159.25, 20.75 if len(value) == 3 else 28.75
    right = text + 24
    width = left + right
    return (f'<svg xmlns="http://www.w3.org/2000/svg" width="{width:g}" height="28" role="img" aria-label="OpenSSF Scorecard: {value}"><title>OpenSSF Scorecard: {value}</title>'
            f'<g shape-rendering="crispEdges"><rect width="{left}" height="28" fill="#555"/><rect x="{left}" width="{right:g}" height="28" fill="{colour}"/></g>'
            '<g fill="#fff" text-anchor="middle" font-family="Verdana,Geneva,DejaVu Sans,sans-serif" text-rendering="geometricPrecision" font-size="10">'
            f'<text x="79.625" y="17.5" textLength="135.25">OPENSSF SCORECARD</text><text x="{left + right / 2:g}" y="17.5" textLength="{text}" font-weight="bold">{value}</text></g></svg>\n')


def strip_ids(svg: str) -> str:  # helper for tests: compare structure without the embedded image data
    return re.sub(r"data:image/jpeg;base64,[A-Za-z0-9+/=]+", "data:", svg)
