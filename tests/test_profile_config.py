"""Tests for profile.config.json itself: no network, no generator."""

import json
import re
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG = json.loads((ROOT / "profile.config.json").read_text(encoding="utf-8"))


def name(item):
    return item if isinstance(item, str) else item["repo"]


def test_every_repo_is_listed_once():
    names = [name(i) for i in CONFIG["featured"]] + [name(i) for g in CONFIG["groups"] for i in g["items"]]
    assert [n for n, count in Counter(n.lower() for n in names).items() if count > 1] == []


def test_every_text_has_a_polish_version():
    missing = []

    def walk(node, where):
        if isinstance(node, dict):
            missing.extend(f"{where}.{key}" for key in ("title", "text", "sub", "note") if key in node and not node.get(f"{key}_pl"))
            for key, value in node.items():
                walk(value, f"{where}.{key}")
        elif isinstance(node, list):
            for i, value in enumerate(node):
                walk(value, f"{where}[{i}]")

    walk(CONFIG, "config")
    assert missing == []


def test_the_pipeline_tile_names_the_real_refresh_interval():
    workflow = (ROOT / ".github" / "workflows" / "readme.yml").read_text(encoding="utf-8")
    hours = re.search(r"cron: '\S+ (\S+) ", workflow).group(1)
    profile = next(step for step in CONFIG["infra"]["pipeline"] if step["title"] == "Profile")
    assert hours == "*"  # every hour; when the schedule changes, change the two texts below as well
    assert "every hour" in profile["sub"] and "co godzinę" in profile["sub_pl"]
