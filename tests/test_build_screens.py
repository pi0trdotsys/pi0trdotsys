"""Tests for scripts/build_screens.py: image composition and the freshness rule, no network."""

import sys
from pathlib import Path

PIL = __import__("pytest").importorskip("PIL")
from PIL import Image  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_screens as s  # noqa: E402


def test_stale_only_when_the_app_moved_on_by_more_than_the_limit():
    assert s.is_stale("2026-10-01T00:00:00Z", "2026-12-08T00:00:00Z")
    assert not s.is_stale("2026-11-20T00:00:00Z", "2026-12-08T00:00:00Z")
    assert not s.is_stale("2026-12-08T00:00:00Z", "2026-10-01T00:00:00Z")  # screenshot newer than the app


def test_compose_gives_equal_heights_rounded_transparent_corners_and_both_frames():
    shots = [Image.new("RGBA", (300, 600), (255, 0, 0, 255)), Image.new("RGBA", (500, 600), (0, 255, 0, 255))]
    dark = s.compose(shots, s.FRAMES["screens.png"])
    light = s.compose(shots, s.FRAMES["screens-light.png"])
    assert dark.size == light.size == (s.PAD * 2 + 300 + 500 + s.GAP, s.HEIGHT + s.PAD * 2)
    assert dark.getpixel((0, 0))[3] == 0  # outside the strip stays transparent
    assert dark.getpixel((s.PAD, s.PAD))[3] == 0  # rounded corner of the first tile
    assert dark.getpixel((s.PAD + 150, s.PAD + 1)) != light.getpixel((s.PAD + 150, s.PAD + 1))  # frame colour differs
